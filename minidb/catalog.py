"""M4: catálogo. Guarda as definições das tabelas na página 1 do arquivo.

Arquivo do catálogo:
    página 0  cabeçalho: magic "MDB1"
    página 1  catálogo: [tamanho:u32][JSON em UTF-8]

É relido ao abrir o arquivo. Os dados de cada tabela ficam em arquivos
próprios (<arquivo>.<tabela>.heap e .idx), ver table.py.
"""
import json
import struct
from dataclasses import dataclass

from .config import PAGE_SIZE
from .errors import SQLError
from .storage import BufferPool, DiskManager

MAGIC = b"MDB1"
TEXT_SIZE = 32  # bytes de uma coluna TEXT
_LEN = struct.Struct("<I")
_MAX_JSON = PAGE_SIZE - _LEN.size


@dataclass(frozen=True)
class TableDef:
    name: str
    columns: tuple[tuple[str, str], ...]  # (nome, "INT" | "TEXT")

    @property
    def fmt(self) -> str:
        """Formato do struct do registro: INT = 8 bytes, TEXT = 32 bytes."""
        return "<" + "".join(
            "q" if typ == "INT" else f"{TEXT_SIZE}s" for _, typ in self.columns
        )

    @property
    def indexed(self) -> bool:
        """A primeira coluna, se for INT, é chave única e ganha índice B+."""
        return self.columns[0][1] == "INT"

    def col_index(self, name: str) -> int:
        for i, (col, _) in enumerate(self.columns):
            if col == name:
                return i
        raise SQLError(f"coluna inexistente: {name}")


class Catalog:
    def __init__(self, path: str):
        self.disk = DiskManager(path)
        self.pool = BufferPool(self.disk, 2)
        self._tables: dict[str, TableDef] = {}
        if self.disk.num_pages == 0:
            with self.pool.create() as page:  # página 0: cabeçalho
                page.data[: len(MAGIC)] = MAGIC
            with self.pool.create():  # página 1: catálogo vazio
                pass
            self._save()
        else:
            try:
                self._load()
            except Exception:
                self.disk.close()  # não deixa o arquivo aberto se o formato é inválido
                raise

    def _load(self) -> None:
        with self.pool.use(0) as header:
            if bytes(header.data[: len(MAGIC)]) != MAGIC:
                raise SQLError("o arquivo não é um banco minidb")
        with self.pool.use(1) as page:
            (size,) = _LEN.unpack_from(page.data, 0)
            raw = bytes(page.data[_LEN.size : _LEN.size + size])
        if size:
            for name, cols in json.loads(raw)["tables"].items():
                self._tables[name] = TableDef(name, tuple(map(tuple, cols)))

    def _save(self) -> None:
        raw = json.dumps(
            {"tables": {n: t.columns for n, t in self._tables.items()}}
        ).encode("utf-8")
        if len(raw) > _MAX_JSON:
            raise SQLError("catálogo cheio (cabe em uma página)")
        with self.pool.use(1, dirty=True) as page:
            page.data[:] = bytes(PAGE_SIZE)
            _LEN.pack_into(page.data, 0, len(raw))
            page.data[_LEN.size : _LEN.size + len(raw)] = raw
        self.pool.flush_all()

    def create_table(self, name: str, columns: list[tuple[str, str]]) -> TableDef:
        if name in self._tables:
            raise SQLError(f"tabela já existe: {name}")
        names = [c for c, _ in columns]
        if len(set(names)) != len(names):
            raise SQLError("nomes de coluna repetidos")
        self._tables[name] = TableDef(name, tuple(columns))
        self._save()
        return self._tables[name]

    def get(self, name: str) -> TableDef:
        if name not in self._tables:
            raise SQLError(f"tabela inexistente: {name}")
        return self._tables[name]

    def close(self) -> None:
        self.pool.flush_all()
        self.disk.close()
