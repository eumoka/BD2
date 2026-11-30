"""Junta tudo: SQL -> parser -> catálogo -> executor/tabelas -> transações."""
from .catalog import Catalog
from .errors import SQLError
from .executor import plan_select
from .sql import (
    Begin,
    Commit,
    CreateTable,
    Insert,
    Rollback,
    Select,
    parse_statement,
    split_statements,
    tokenize,
)
from .storage import RID
from .table import Table
from .transaction import TransactionManager


class Database:
    def __init__(self, path: str):
        self.path = path
        self.catalog = Catalog(path)
        self.tx = TransactionManager(path + ".log")
        self._tables: dict[str, Table] = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        if self.tx.in_transaction:  # transação aberta ao fechar: desfaz
            self.tx.rollback(self._undo)
        for table in self._tables.values():
            table.close()
        self.catalog.close()
        self.tx.close()

    def table(self, name: str) -> Table:
        tdef = self.catalog.get(name)  # recusa tabela inexistente antes dos dados
        if name not in self._tables:
            self._tables[name] = Table(self.path, tdef)
        return self._tables[name]

    # --- execução --------------------------------------------------------
    def run(self, sql: str) -> list[str]:
        """Executa um script e devolve as linhas de saída, uma por resultado."""
        try:
            tokens = tokenize(sql)
        except SQLError as e:
            return [f"ERRO: {e}"]
        out: list[str] = []
        for group in split_statements(tokens):
            try:
                out.extend(self._execute(parse_statement(group)))
            except SQLError as e:
                out.append(f"ERRO: {e}")
        return out

    def _execute(self, stmt) -> list[str]:
        if isinstance(stmt, Begin):
            self.tx.begin()
            return ["OK"]
        if isinstance(stmt, Commit):
            self.tx.commit()
            self._flush_tables()  # dados confirmados vão para o disco
            return ["OK"]
        if isinstance(stmt, Rollback):
            self.tx.rollback(self._undo)
            return ["OK"]
        if isinstance(stmt, CreateTable):
            if self.tx.in_transaction:
                raise SQLError("CREATE TABLE não é permitido dentro de transação")
            self.catalog.create_table(stmt.name, stmt.columns)
            return ["OK"]
        if isinstance(stmt, Insert):
            return self._insert(stmt)
        if isinstance(stmt, Select):
            table = self.table(stmt.table)
            rows = ["|".join(map(str, row)) for row in plan_select(table, stmt.where)]
            n = len(rows)
            return rows + [f"({n} linha{'' if n == 1 else 's'})"]
        raise SQLError("comando não suportado")

    def _insert(self, stmt: Insert) -> list[str]:
        table = self.table(stmt.table)
        table.check_insert(stmt.values)  # erros aqui não deixam rastro no log
        autocommit = not self.tx.in_transaction
        if autocommit:
            self.tx.begin()
        try:
            rid = table.insert_row(stmt.values)
            self.tx.log_change("INSERT", stmt.table, rid, None, stmt.values)
        except Exception:
            if autocommit:
                self.tx.rollback(self._undo)
            raise
        if autocommit:
            self.tx.commit()
            self._flush_tables()
        return ["OK 1"]

    def _undo(self, record: dict) -> None:
        """Desfaz uma mudança registrada no log, usando o valor 'antes'/'depois'."""
        if record["op"] == "INSERT":
            self.table(record["table"]).delete_row(RID(*record["rid"]), record["after"])
        else:
            raise SQLError(f"não sei desfazer {record['op']}")

    def _flush_tables(self) -> None:
        for table in self._tables.values():
            table.flush()
