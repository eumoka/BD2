"""Arquivo de heap: conjunto de páginas com registros de tamanho fixo."""
from typing import Iterator

from .buffer import BufferPool
from .page import RID


class HeapFile:
    def __init__(self, pool: BufferPool, record_size: int):
        self.pool = pool
        self.record_size = record_size
        self._free_pages: list[int] = []  # páginas que ainda têm slot livre
        for pid in range(pool.disk.num_pages):
            with pool.use(pid) as page:
                if page.is_formatted and page.record_size != record_size:
                    raise ValueError(
                        f"arquivo usa registros de {page.record_size} bytes, "
                        f"esperado {record_size}"
                    )
                if not page.is_formatted or not page.is_full:
                    self._free_pages.append(pid)

    def insert(self, record: bytes) -> RID:
        while self._free_pages:
            pid = self._free_pages[-1]
            with self.pool.use(pid, dirty=True) as page:
                if not page.is_formatted:
                    page.format(self.record_size)
                if not page.is_full:
                    slot = page.insert(record)
                    if page.is_full:
                        self._free_pages.pop()
                    return RID(pid, slot)
            self._free_pages.pop()  # estava cheia
        with self.pool.create() as page:  # nenhuma página livre: cria outra
            page.format(self.record_size)
            slot = page.insert(record)
            if not page.is_full:
                self._free_pages.append(page.page_id)
            return RID(page.page_id, slot)

    def get(self, rid: RID) -> bytes:
        with self.pool.use(rid.page_id) as page:
            return page.get(rid.slot)

    def update(self, rid: RID, record: bytes) -> None:
        with self.pool.use(rid.page_id, dirty=True) as page:
            page.update(rid.slot, record)

    def delete(self, rid: RID) -> None:
        with self.pool.use(rid.page_id, dirty=True) as page:
            page.delete(rid.slot)
        if rid.page_id not in self._free_pages:
            self._free_pages.append(rid.page_id)

    def scan(self) -> Iterator[tuple[RID, bytes]]:
        for pid in range(self.pool.disk.num_pages):
            with self.pool.use(pid) as page:
                rows = list(page.records()) if page.is_formatted else []
            for slot, record in rows:
                yield RID(pid, slot), record

    def flush(self) -> None:
        self.pool.flush_all()
