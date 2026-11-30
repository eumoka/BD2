"""M3: nó da árvore B+ e sua serialização em uma página.

Layout (little-endian):

    [tipo:u8][n:u16][proximo:i32]     cabeçalho de 7 bytes
    folha:   n * ([chave:i64][page_id:i32][slot:u16])
    interno: n chaves i64, seguidas de n+1 filhos i32

`proximo` só vale nas folhas: página da folha à direita (-1 = última).
"""
import struct
from dataclasses import dataclass, field

from ..config import PAGE_SIZE
from ..storage.page import RID

LEAF, INTERNAL = 1, 2
NO_PAGE = -1

_HEADER = struct.Struct("<BHi")
_LEAF_ENTRY = struct.Struct("<qiH")
_KEY = struct.Struct("<q")
_CHILD = struct.Struct("<i")

MAX_LEAF_KEYS = (PAGE_SIZE - _HEADER.size) // _LEAF_ENTRY.size
MAX_INTERNAL_KEYS = (PAGE_SIZE - _HEADER.size - _CHILD.size) // (
    _KEY.size + _CHILD.size
)


@dataclass
class Node:
    is_leaf: bool
    keys: list[int] = field(default_factory=list)
    rids: list[RID] = field(default_factory=list)  # só folha
    children: list[int] = field(default_factory=list)  # só interno
    next_leaf: int = NO_PAGE

    def to_bytes(self) -> bytes:
        buf = bytearray(PAGE_SIZE)
        kind = LEAF if self.is_leaf else INTERNAL
        _HEADER.pack_into(buf, 0, kind, len(self.keys), self.next_leaf)
        off = _HEADER.size
        if self.is_leaf:
            for key, rid in zip(self.keys, self.rids):
                _LEAF_ENTRY.pack_into(buf, off, key, rid.page_id, rid.slot)
                off += _LEAF_ENTRY.size
        else:
            for key in self.keys:
                _KEY.pack_into(buf, off, key)
                off += _KEY.size
            for child in self.children:
                _CHILD.pack_into(buf, off, child)
                off += _CHILD.size
        return bytes(buf)

    @classmethod
    def from_bytes(cls, data: bytes) -> "Node":
        kind, n, next_leaf = _HEADER.unpack_from(data, 0)
        off = _HEADER.size
        if kind == LEAF:
            keys, rids = [], []
            for _ in range(n):
                key, pid, slot = _LEAF_ENTRY.unpack_from(data, off)
                keys.append(key)
                rids.append(RID(pid, slot))
                off += _LEAF_ENTRY.size
            return cls(True, keys=keys, rids=rids, next_leaf=next_leaf)
        if kind == INTERNAL:
            keys = []
            for _ in range(n):
                keys.append(_KEY.unpack_from(data, off)[0])
                off += _KEY.size
            children = []
            for _ in range(n + 1):
                children.append(_CHILD.unpack_from(data, off)[0])
                off += _CHILD.size
            return cls(False, keys=keys, children=children)
        raise ValueError(f"tipo de nó inválido: {kind}")
