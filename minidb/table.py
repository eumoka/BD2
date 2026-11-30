"""Uma tabela em disco: HeapFile (linhas) + BPlusTree (índice da 1ª coluna INT)."""
from typing import Iterator

from .catalog import TEXT_SIZE, TableDef
from .errors import SQLError
from .index import BPlusTree
from .storage import BufferPool, DiskManager, HeapFile, RecordCodec, RID


class Table:
    def __init__(self, db_path: str, tdef: TableDef, pool_size: int = 8):
        self.tdef = tdef
        self.codec = RecordCodec(tdef.fmt)
        base = f"{db_path}.{tdef.name}"
        self._heap_disk = DiskManager(base + ".heap")
        self.heap = HeapFile(BufferPool(self._heap_disk, pool_size), self.codec.size)
        self._index_disk = None
        self.index: BPlusTree | None = None
        if tdef.indexed:
            self._index_disk = DiskManager(base + ".idx")
            self.index = BPlusTree(BufferPool(self._index_disk, pool_size))

    # --- validação -------------------------------------------------------
    def check_insert(self, values: list) -> None:
        """Recusa a linha antes de qualquer escrita (tipo, tamanho, chave repetida)."""
        cols = self.tdef.columns
        if len(values) != len(cols):
            raise SQLError(f"esperava {len(cols)} valores, recebeu {len(values)}")
        for (name, typ), value in zip(cols, values):
            if typ == "INT":
                if not isinstance(value, int) or abs(value) >= 2**63:
                    raise SQLError(f"coluna {name} espera INT, recebeu {value!r}")
            elif not isinstance(value, str) or len(value.encode()) > TEXT_SIZE:
                raise SQLError(
                    f"coluna {name} espera TEXT de até {TEXT_SIZE} bytes, "
                    f"recebeu {value!r}"
                )
        if self.index is not None and self.index.search(values[0]) is not None:
            raise SQLError(f"chave duplicada: {values[0]}")

    # --- escrita ---------------------------------------------------------
    def insert_row(self, values: list) -> RID:
        rid = self.heap.insert(self.codec.encode(tuple(values)))
        if self.index is not None:
            self.index.insert(values[0], rid)
        return rid

    def delete_row(self, rid: RID, values: list) -> None:
        self.heap.delete(rid)
        if self.index is not None:
            self.index.delete(values[0])

    # --- leitura ---------------------------------------------------------
    def scan(self) -> Iterator[tuple]:
        for _, raw in self.heap.scan():
            yield self.codec.decode(raw)

    def lookup(self, key: int) -> tuple | None:
        rid = self.index.search(key) if self.index is not None else None
        return None if rid is None else self.codec.decode(self.heap.get(rid))

    def disk_reads(self) -> int:
        """Páginas lidas do disco (tabela + índice): serve para comparar planos."""
        return self._heap_disk.reads + (self._index_disk.reads if self._index_disk else 0)

    # --- ciclo de vida ---------------------------------------------------
    def flush(self) -> None:
        self.heap.flush()
        if self.index is not None:
            self.index.flush()

    def close(self) -> None:
        self.flush()
        self._heap_disk.close()
        if self._index_disk is not None:
            self._index_disk.close()
