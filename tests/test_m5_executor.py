import os
import tempfile
import unittest

from minidb.database import Database
from minidb.executor import Filter, IndexScan, SeqScan, plan_select


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "e.db"))
        self.db.run("CREATE TABLE aluno (id INT, nome TEXT);")
        for i in range(200):
            self.db.run(f"INSERT INTO aluno VALUES ({i}, 'n{i % 5}');")
        self.table = self.db.table("aluno")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_seq_scan_returns_all_rows(self):
        self.assertEqual(len(list(SeqScan(self.table))), 200)

    def test_filter_on_non_indexed_column(self):
        plan = plan_select(self.table, ("nome", "n3"))
        self.assertIsInstance(plan, Filter)
        self.assertEqual({r[1] for r in plan}, {"n3"})
        self.assertEqual(len(list(plan)), 40)

    def test_index_scan_on_key(self):
        plan = plan_select(self.table, ("id", 137))
        self.assertIsInstance(plan, IndexScan)
        self.assertEqual(list(plan), [(137, "n2")])

    def test_index_scan_missing_key(self):
        self.assertEqual(list(plan_select(self.table, ("id", 999))), [])

    def test_where_wrong_type_on_key_returns_nothing(self):
        self.assertEqual(list(plan_select(self.table, ("id", "x"))), [])

    def test_unknown_column_refused(self):
        out = self.db.run("SELECT * FROM aluno WHERE foo = 1;")
        self.assertTrue(out[0].startswith("ERRO: coluna inexistente"))

    def test_iterator_protocol_is_lazy(self):
        scan = SeqScan(self.table)
        scan.open()
        self.assertEqual(scan.next(), (0, "n0"))
        self.assertEqual(scan.next(), (1, "n1"))
        scan.close()

    def test_index_scan_reads_fewer_pages_than_seq_scan(self):
        # tabela maior que o cache (8 páginas), para a varredura precisar ir ao disco
        self.db.run("BEGIN;")
        for i in range(200, 1500):
            self.db.run(f"INSERT INTO aluno VALUES ({i}, 'n{i % 5}');")
        self.db.run("COMMIT;")
        self.db.close()
        self.db = Database(os.path.join(self.tmp.name, "e.db"))
        t = self.db.table("aluno")
        start = t.disk_reads()
        list(plan_select(t, ("id", 150)))
        by_index = t.disk_reads() - start
        start = t.disk_reads()
        list(plan_select(t, ("nome", "n1")))
        by_scan = t.disk_reads() - start
        self.assertLess(by_index, by_scan)


if __name__ == "__main__":
    unittest.main()
