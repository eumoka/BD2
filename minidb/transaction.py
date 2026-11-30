"""M6: transações com log de valor antes e depois.

O log é um arquivo de texto, uma linha JSON por evento:

    {"tx": 1, "op": "BEGIN"}
    {"tx": 1, "op": "INSERT", "table": "aluno", "rid": [0, 3],
     "before": null, "after": [1, 20260001]}
    {"tx": 1, "op": "COMMIT"}

- COMMIT: grava o marcador e força o log para o disco (fsync).
- ROLLBACK: desfaz os registros da transação, do último para o primeiro.

Limite: uma transação por vez e sem recuperação após queda (isso é o M7).
"""
import json
import os
from typing import Callable

from .errors import SQLError


class TransactionManager:
    def __init__(self, log_path: str):
        self.active: int | None = None
        self._changes: list[dict] = []  # mudanças da transação ativa
        self._next_id = self._last_tx_id(log_path) + 1
        self._log = open(log_path, "a", encoding="utf-8")

    @staticmethod
    def _last_tx_id(path: str) -> int:
        last = 0
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        last = max(last, json.loads(line)["tx"])
        return last

    @property
    def in_transaction(self) -> bool:
        return self.active is not None

    def _write(self, record: dict) -> None:
        self._log.write(json.dumps({"tx": self.active, **record}) + "\n")

    def _sync(self) -> None:
        self._log.flush()
        os.fsync(self._log.fileno())

    def begin(self) -> None:
        if self.in_transaction:
            raise SQLError("já existe uma transação ativa")
        self.active = self._next_id
        self._next_id += 1
        self._changes = []
        self._write({"op": "BEGIN"})

    def log_change(self, op: str, table: str, rid, before, after) -> None:
        record = {
            "op": op,
            "table": table,
            "rid": list(rid),
            "before": before,
            "after": after,
        }
        self._write(record)
        self._changes.append(record)

    def commit(self) -> None:
        if not self.in_transaction:
            raise SQLError("não há transação ativa")
        self._write({"op": "COMMIT"})
        self._sync()  # só depois disto o COMMIT é durável
        self.active = None

    def rollback(self, undo: Callable[[dict], None]) -> None:
        if not self.in_transaction:
            raise SQLError("não há transação ativa")
        for record in reversed(self._changes):
            undo(record)
        self._write({"op": "ROLLBACK"})
        self._sync()
        self.active = None

    def close(self) -> None:
        self._log.close()
