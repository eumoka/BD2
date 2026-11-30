"""M5: executor no modelo iterador (open / next / close).

Cada operador devolve uma linha (tupla) por chamada de next() e None no fim.
Os operadores se encaixam: Filter puxa linhas do seu filho.
"""
from typing import Callable, Iterator

from .errors import SQLError
from .table import Table


class Operator:
    def open(self) -> None: ...

    def next(self) -> tuple | None: ...

    def close(self) -> None: ...

    def __iter__(self) -> Iterator[tuple]:
        self.open()
        try:
            while (row := self.next()) is not None:
                yield row
        finally:
            self.close()


class SeqScan(Operator):
    """Varredura sequencial: lê todas as páginas da tabela."""

    def __init__(self, table: Table):
        self.table = table

    def open(self) -> None:
        self._rows = self.table.scan()

    def next(self) -> tuple | None:
        return next(self._rows, None)


class IndexScan(Operator):
    """Varredura por índice: desce na árvore B+ e lê só a linha da chave."""

    def __init__(self, table: Table, key: int):
        self.table = table
        self.key = key

    def open(self) -> None:
        self._done = False

    def next(self) -> tuple | None:
        if self._done:
            return None
        self._done = True
        return self.table.lookup(self.key)


class Filter(Operator):
    """Deixa passar só as linhas que satisfazem o predicado."""

    def __init__(self, child: Operator, predicate: Callable[[tuple], bool]):
        self.child = child
        self.predicate = predicate

    def open(self) -> None:
        self.child.open()

    def next(self) -> tuple | None:
        while (row := self.child.next()) is not None:
            if self.predicate(row):
                return row
        return None

    def close(self) -> None:
        self.child.close()


def plan_select(table: Table, where: tuple[str, object] | None) -> Operator:
    """Escolhe o plano: índice se o WHERE é igualdade na coluna indexada."""
    if where is None:
        return SeqScan(table)
    col, value = where
    pos = table.tdef.col_index(col)
    if table.index is not None and pos == 0:
        if not isinstance(value, int):
            return Filter(SeqScan(table), lambda row: False)
        return IndexScan(table, value)
    return Filter(SeqScan(table), lambda row: row[pos] == value)
