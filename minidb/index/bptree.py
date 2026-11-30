"""M3: árvore B+ com chaves inteiras únicas, guardada em páginas do BufferPool.

Arquivo do índice:
    página 0  meta: [magic:4s][raiz:i32][max_folha:H][max_interno:H]
    página 1+ nós (ver node.py)

Só há busca e inserção (com divisão de nó). Remoção é tópico à parte.
"""
import struct
from bisect import bisect_left, bisect_right
from typing import Iterator

from ..storage.buffer import BufferPool
from ..storage.page import RID
from .node import MAX_INTERNAL_KEYS, MAX_LEAF_KEYS, NO_PAGE, Node

_META = struct.Struct("<4siHH")
_MAGIC = b"BPT1"
_META_PAGE = 0


class DuplicateKeyError(KeyError):
    pass


class BPlusTree:
    def __init__(
        self,
        pool: BufferPool,
        max_leaf_keys: int | None = None,
        max_internal_keys: int | None = None,
    ):
        """max_*_keys pequenos servem para forçar divisões nos testes.

        Em um arquivo já existente os valores gravados na meta prevalecem.
        """
        self.pool = pool
        if pool.disk.num_pages == 0:
            self.max_leaf = max_leaf_keys or MAX_LEAF_KEYS
            self.max_internal = max_internal_keys or MAX_INTERNAL_KEYS
            if not 2 <= self.max_leaf <= MAX_LEAF_KEYS:
                raise ValueError("max_leaf_keys fora do intervalo")
            if not 3 <= self.max_internal <= MAX_INTERNAL_KEYS:
                raise ValueError("max_internal_keys fora do intervalo")
            with self.pool.create():  # página 0: meta
                pass
            self.root = self._new_node(Node(is_leaf=True))
            self._write_meta()
        else:
            self._read_meta()

    # --- meta ------------------------------------------------------------
    def _write_meta(self) -> None:
        with self.pool.use(_META_PAGE, dirty=True) as page:
            page.data[: _META.size] = _META.pack(
                _MAGIC, self.root, self.max_leaf, self.max_internal
            )

    def _read_meta(self) -> None:
        with self.pool.use(_META_PAGE) as page:
            magic, self.root, self.max_leaf, self.max_internal = _META.unpack_from(
                page.data, 0
            )
        if magic != _MAGIC:
            raise ValueError("arquivo não é um índice B+")

    # --- acesso a nós ----------------------------------------------------
    def _read(self, page_id: int) -> Node:
        with self.pool.use(page_id) as page:
            return Node.from_bytes(page.data)

    def _write(self, page_id: int, node: Node) -> None:
        with self.pool.use(page_id, dirty=True) as page:
            page.data[:] = node.to_bytes()

    def _new_node(self, node: Node) -> int:
        with self.pool.create() as page:
            page.data[:] = node.to_bytes()
            return page.page_id

    # --- busca -----------------------------------------------------------
    def _find_leaf(self, key: int) -> tuple[int, Node]:
        page_id = self.root
        node = self._read(page_id)
        while not node.is_leaf:
            page_id = node.children[bisect_right(node.keys, key)]
            node = self._read(page_id)
        return page_id, node

    def search(self, key: int) -> RID | None:
        _, leaf = self._find_leaf(key)
        i = bisect_left(leaf.keys, key)
        if i < len(leaf.keys) and leaf.keys[i] == key:
            return leaf.rids[i]
        return None

    def range(self, low: int | None = None, high: int | None = None) -> Iterator[tuple[int, RID]]:
        """Chaves em [low, high], em ordem, seguindo o encadeamento das folhas."""
        if low is None:
            page_id, leaf = self._leftmost_leaf()
        else:
            _, leaf = self._find_leaf(low)
        while True:
            start = 0 if low is None else bisect_left(leaf.keys, low)
            for key, rid in zip(leaf.keys[start:], leaf.rids[start:]):
                if high is not None and key > high:
                    return
                yield key, rid
            if leaf.next_leaf == NO_PAGE:
                return
            leaf = self._read(leaf.next_leaf)
            low = None

    def _leftmost_leaf(self) -> tuple[int, Node]:
        page_id = self.root
        node = self._read(page_id)
        while not node.is_leaf:
            page_id = node.children[0]
            node = self._read(page_id)
        return page_id, node

    def __iter__(self) -> Iterator[tuple[int, RID]]:
        return self.range()

    # --- inserção --------------------------------------------------------
    def insert(self, key: int, rid: RID) -> None:
        split = self._insert(self.root, key, rid)
        if split is not None:  # a raiz dividiu: a árvore ganha um nível
            sep, right_id = split
            new_root = Node(False, keys=[sep], children=[self.root, right_id])
            self.root = self._new_node(new_root)
            self._write_meta()

    def _insert(self, page_id: int, key: int, rid: RID) -> tuple[int, int] | None:
        """Insere na subárvore. Devolve (chave separadora, página nova) se dividiu."""
        node = self._read(page_id)
        if node.is_leaf:
            i = bisect_left(node.keys, key)
            if i < len(node.keys) and node.keys[i] == key:
                raise DuplicateKeyError(key)
            node.keys.insert(i, key)
            node.rids.insert(i, rid)
            if len(node.keys) <= self.max_leaf:
                self._write(page_id, node)
                return None
            return self._split_leaf(page_id, node)

        i = bisect_right(node.keys, key)
        split = self._insert(node.children[i], key, rid)
        if split is None:
            return None
        sep, right_id = split
        node.keys.insert(i, sep)
        node.children.insert(i + 1, right_id)
        if len(node.keys) <= self.max_internal:
            self._write(page_id, node)
            return None
        return self._split_internal(page_id, node)

    def _split_leaf(self, page_id: int, node: Node) -> tuple[int, int]:
        mid = len(node.keys) // 2
        right = Node(
            True,
            keys=node.keys[mid:],
            rids=node.rids[mid:],
            next_leaf=node.next_leaf,
        )
        right_id = self._new_node(right)
        node.keys, node.rids = node.keys[:mid], node.rids[:mid]
        node.next_leaf = right_id
        self._write(page_id, node)
        return right.keys[0], right_id  # a chave sobe e também continua na folha

    def _split_internal(self, page_id: int, node: Node) -> tuple[int, int]:
        mid = len(node.keys) // 2
        sep = node.keys[mid]  # a chave do meio sobe e sai deste nível
        right = Node(
            False, keys=node.keys[mid + 1 :], children=node.children[mid + 1 :]
        )
        right_id = self._new_node(right)
        node.keys, node.children = node.keys[:mid], node.children[: mid + 1]
        self._write(page_id, node)
        return sep, right_id

    # --- remoção simples (usada pelo ROLLBACK) ---------------------------
    def delete(self, key: int) -> bool:
        """Tira a chave da folha. Sem fusão nem redistribuição de nós (isso é
        o tópico 4): a folha pode ficar com poucas chaves, mas a árvore continua
        correta."""
        page_id, leaf = self._find_leaf(key)
        i = bisect_left(leaf.keys, key)
        if i == len(leaf.keys) or leaf.keys[i] != key:
            return False
        del leaf.keys[i], leaf.rids[i]
        self._write(page_id, leaf)
        return True

    # --- utilidades ------------------------------------------------------
    def height(self) -> int:
        h, node = 1, self._read(self.root)
        while not node.is_leaf:
            node = self._read(node.children[0])
            h += 1
        return h

    def check_invariants(self) -> None:
        """Levanta AssertionError se alguma propriedade da árvore B+ falhar."""
        depths: set[int] = set()
        leaves: list[int] = []

        def walk(pid: int, lo, hi, depth: int) -> None:
            node = self._read(pid)
            assert node.keys == sorted(node.keys), "chaves fora de ordem"
            assert len(set(node.keys)) == len(node.keys), "chave repetida"
            for k in node.keys:
                assert lo is None or k >= lo, "chave abaixo do limite do pai"
                assert hi is None or k < hi, "chave acima do limite do pai"
            if node.is_leaf:
                assert len(node.keys) <= self.max_leaf
                depths.add(depth)
                leaves.append(pid)
                return
            assert len(node.keys) <= self.max_internal
            assert len(node.children) == len(node.keys) + 1
            bounds = [lo, *node.keys, hi]
            for j, child in enumerate(node.children):
                walk(child, bounds[j], bounds[j + 1], depth + 1)

        walk(self.root, None, None, 1)
        assert len(depths) == 1, "folhas em profundidades diferentes"
        for a, b in zip(leaves, leaves[1:]):
            assert self._read(a).next_leaf == b, "encadeamento de folhas quebrado"
        assert self._read(leaves[-1]).next_leaf == NO_PAGE

    def flush(self) -> None:
        self.pool.flush_all()
