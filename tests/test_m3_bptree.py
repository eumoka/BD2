import os
import random
import tempfile
import unittest

from minidb.index import BPlusTree, DuplicateKeyError
from minidb.index.node import Node
from minidb.storage import BufferPool, DiskManager, RID


def rid(k: int) -> RID:
    return RID(k // 10, k % 10)


class NodeTests(unittest.TestCase):
    def test_leaf_roundtrip(self):
        n = Node(True, keys=[1, 5, 9], rids=[rid(1), rid(5), rid(9)], next_leaf=7)
        self.assertEqual(Node.from_bytes(n.to_bytes()), n)

    def test_internal_roundtrip(self):
        n = Node(False, keys=[10, 20], children=[2, 3, 4])
        self.assertEqual(Node.from_bytes(n.to_bytes()), n)

    def test_negative_keys(self):
        n = Node(True, keys=[-5, 0], rids=[rid(1), rid(2)])
        self.assertEqual(Node.from_bytes(n.to_bytes()).keys, [-5, 0])


class BPlusTreeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "i.db")

    def tearDown(self):
        self.tmp.cleanup()

    def open(self, pool_size=4, leaf=4, internal=4):
        disk = DiskManager(self.path)
        return disk, BPlusTree(BufferPool(disk, pool_size), leaf, internal)

    def test_search_in_empty_tree(self):
        disk, t = self.open()
        self.assertIsNone(t.search(1))
        self.assertEqual(list(t), [])
        disk.close()

    def test_insert_and_search(self):
        disk, t = self.open()
        for k in (5, 1, 9, 3):
            t.insert(k, rid(k))
        self.assertEqual(t.search(3), rid(3))
        self.assertIsNone(t.search(4))
        self.assertEqual(t.height(), 1)
        disk.close()

    def test_root_leaf_split_grows_height(self):
        disk, t = self.open(leaf=4)
        for k in range(1, 6):  # 5 chaves > 4: divide
            t.insert(k, rid(k))
        self.assertEqual(t.height(), 2)
        t.check_invariants()
        self.assertEqual([k for k, _ in t], [1, 2, 3, 4, 5])
        disk.close()

    def test_internal_split_grows_height_to_three(self):
        disk, t = self.open(leaf=2, internal=3)
        for k in range(1, 40):
            t.insert(k, rid(k))
        self.assertGreaterEqual(t.height(), 3)
        t.check_invariants()
        disk.close()

    def test_duplicate_rejected(self):
        disk, t = self.open()
        t.insert(1, rid(1))
        with self.assertRaises(DuplicateKeyError):
            t.insert(1, rid(2))
        self.assertEqual(t.search(1), rid(1))
        disk.close()

    def test_random_inserts_match_dict(self):
        rng = random.Random(42)
        keys = rng.sample(range(-5000, 5000), 1500)
        disk, t = self.open(pool_size=3, leaf=4, internal=4)
        for k in keys:
            t.insert(k, rid(abs(k)))
        t.check_invariants()
        for k in keys:
            self.assertEqual(t.search(k), rid(abs(k)))
        self.assertEqual([k for k, _ in t], sorted(keys))
        disk.close()

    def test_descending_and_ascending_inserts(self):
        for order in (range(300), range(300, 0, -1)):
            disk, t = self.open(leaf=3, internal=3)
            for k in order:
                t.insert(k, rid(k))
            t.check_invariants()
            self.assertEqual(len(list(t)), 300)
            disk.close()
            os.remove(self.path)

    def test_range_scan(self):
        disk, t = self.open(leaf=3, internal=3)
        for k in range(0, 100, 2):
            t.insert(k, rid(k))
        self.assertEqual([k for k, _ in t.range(10, 20)], [10, 12, 14, 16, 18, 20])
        self.assertEqual([k for k, _ in t.range(11, 15)], [12, 14])
        self.assertEqual([k for k, _ in t.range(95, None)], [96, 98])
        self.assertEqual([k for k, _ in t.range(None, 4)], [0, 2, 4])
        self.assertEqual(list(t.range(1000, 2000)), [])
        disk.close()

    def test_persistence_and_reopen_uses_stored_order(self):
        disk, t = self.open(leaf=4, internal=4)
        for k in range(200):
            t.insert(k, rid(k))
        t.flush()
        disk.close()
        disk = DiskManager(self.path)
        t = BPlusTree(BufferPool(disk, 2))  # ordem vem da meta
        self.assertEqual((t.max_leaf, t.max_internal), (4, 4))
        t.check_invariants()
        self.assertEqual(t.search(137), rid(137))
        self.assertEqual(len(list(t)), 200)
        disk.close()

    def test_default_order_from_page_size(self):
        disk, t = self.open(leaf=None, internal=None)
        for k in range(2000):
            t.insert(k, rid(k))
        self.assertGreater(t.max_leaf, 100)
        self.assertEqual(t.height(), 2)
        t.check_invariants()
        disk.close()

    def test_no_pin_leaks_with_tiny_pool(self):
        disk, t = self.open(pool_size=1, leaf=2, internal=3)
        for k in range(100):
            t.insert(k, rid(k))
        self.assertEqual(t.search(50), rid(50))
        disk.close()

    def test_delete(self):
        disk, t = self.open(leaf=3, internal=3)
        for k in range(100):
            t.insert(k, rid(k))
        for k in range(0, 100, 2):
            self.assertTrue(t.delete(k))
        self.assertFalse(t.delete(0))
        self.assertFalse(t.delete(1000))
        t.check_invariants()
        self.assertEqual([k for k, _ in t], list(range(1, 100, 2)))
        self.assertIsNone(t.search(10))
        t.insert(10, rid(10))  # a chave pode voltar
        self.assertEqual(t.search(10), rid(10))
        disk.close()

    def test_not_an_index_file(self):
        disk = DiskManager(self.path)
        pool = BufferPool(disk, 2)
        pool.new_page()
        pool.unpin_page(0, dirty=True)
        with self.assertRaises(ValueError):
            BPlusTree(pool)
        disk.close()


if __name__ == "__main__":
    unittest.main()
