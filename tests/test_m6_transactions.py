import json
import os
import subprocess
import sys
import tempfile
import unittest

from minidb.database import Database


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "t.db")
        self.db = Database(self.path)
        self.db.run("CREATE TABLE aluno (id INT, nome TEXT);")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def reopen(self):
        self.db.close()
        self.db = Database(self.path)

    def log(self):
        with open(self.path + ".log", encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def test_rollback_undoes_inserts(self):
        out = self.db.run(
            "BEGIN; INSERT INTO aluno VALUES (1, 'ana'); "
            "INSERT INTO aluno VALUES (2, 'bia'); SELECT * FROM aluno; "
            "ROLLBACK; SELECT * FROM aluno;"
        )
        self.assertEqual(
            out,
            ["OK", "OK 1", "OK 1", "1|ana", "2|bia", "(2 linhas)", "OK", "(0 linhas)"],
        )

    def test_rollback_also_undoes_the_index(self):
        self.db.run("BEGIN; INSERT INTO aluno VALUES (1, 'ana'); ROLLBACK;")
        self.assertIsNone(self.db.table("aluno").index.search(1))
        # a chave voltou a ficar livre
        self.assertEqual(self.db.run("INSERT INTO aluno VALUES (1, 'zed');"), ["OK 1"])
        self.assertEqual(
            self.db.run("SELECT * FROM aluno WHERE id = 1;"), ["1|zed", "(1 linha)"]
        )

    def test_commit_persists_after_reopen(self):
        self.db.run("BEGIN; INSERT INTO aluno VALUES (1, 'ana'); COMMIT;")
        self.reopen()
        self.assertEqual(self.db.run("SELECT * FROM aluno;"), ["1|ana", "(1 linha)"])

    def test_autocommit_outside_transaction(self):
        self.db.run("INSERT INTO aluno VALUES (1, 'ana');")
        self.assertFalse(self.db.tx.in_transaction)
        self.reopen()
        self.assertEqual(self.db.run("SELECT * FROM aluno;"), ["1|ana", "(1 linha)"])

    def test_rollback_only_undoes_current_transaction(self):
        self.db.run("INSERT INTO aluno VALUES (1, 'ana');")
        self.db.run("BEGIN; INSERT INTO aluno VALUES (2, 'bia'); ROLLBACK;")
        self.assertEqual(self.db.run("SELECT * FROM aluno;"), ["1|ana", "(1 linha)"])

    def test_open_transaction_is_rolled_back_on_close(self):
        self.db.run("BEGIN; INSERT INTO aluno VALUES (1, 'ana');")
        self.reopen()
        self.assertEqual(self.db.run("SELECT * FROM aluno;"), ["(0 linhas)"])

    def test_state_errors(self):
        self.assertEqual(self.db.run("COMMIT;"), ["ERRO: não há transação ativa"])
        self.assertEqual(self.db.run("ROLLBACK;"), ["ERRO: não há transação ativa"])
        self.db.run("BEGIN;")
        self.assertEqual(self.db.run("BEGIN;"), ["ERRO: já existe uma transação ativa"])
        self.db.run("ROLLBACK;")

    def test_create_table_refused_inside_transaction(self):
        self.db.run("BEGIN;")
        out = self.db.run("CREATE TABLE x (a INT);")
        self.assertTrue(out[0].startswith("ERRO"))
        self.db.run("ROLLBACK;")

    def test_failed_statement_keeps_transaction_alive(self):
        out = self.db.run(
            "BEGIN; INSERT INTO aluno VALUES (1, 'ana'); "
            "INSERT INTO aluno VALUES (1, 'dup'); "
            "INSERT INTO aluno VALUES (2, 'bia'); COMMIT; SELECT * FROM aluno;"
        )
        self.assertEqual(out[2], "ERRO: chave duplicada: 1")
        self.assertEqual(out[-3:], ["1|ana", "2|bia", "(2 linhas)"])

    def test_log_has_before_and_after_values(self):
        self.db.run("BEGIN; INSERT INTO aluno VALUES (1, 'ana'); COMMIT;")
        recs = self.log()
        self.assertEqual([r["op"] for r in recs], ["BEGIN", "INSERT", "COMMIT"])
        insert = recs[1]
        self.assertIsNone(insert["before"])
        self.assertEqual(insert["after"], [1, "ana"])
        self.assertEqual({r["tx"] for r in recs}, {1})

    def test_log_marks_rollback_and_ids_increase_across_reopen(self):
        self.db.run("BEGIN; INSERT INTO aluno VALUES (1, 'ana'); ROLLBACK;")
        self.reopen()
        self.db.run("BEGIN; COMMIT;")
        recs = self.log()
        self.assertIn("ROLLBACK", [r["op"] for r in recs])
        self.assertEqual(recs[-1]["tx"], 2)

    def test_rejected_insert_leaves_no_trace_in_log(self):
        self.db.run("INSERT INTO aluno VALUES ('x', 'ana');")
        self.assertEqual(self.log(), [])

    def test_big_rollback_spanning_many_pages(self):
        self.db.run("BEGIN;")
        for i in range(1000):
            self.db.run(f"INSERT INTO aluno VALUES ({i}, 'n');")
        self.db.run("ROLLBACK;")
        self.assertEqual(self.db.run("SELECT * FROM aluno;"), ["(0 linhas)"])
        self.assertEqual(list(self.db.table("aluno").index), [])


class CommandLineTests(unittest.TestCase):
    def run_cli(self, path, sql):
        proc = subprocess.run(
            [sys.executable, "-m", "minidb", path],
            input=sql, capture_output=True, text=True, encoding="utf-8",
        )  # fmt: skip
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.splitlines()

    def test_same_rows_come_back_in_another_process(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "dados.db")
            out = self.run_cli(
                path,
                "CREATE TABLE aluno (id INT, matricula INT);\n"
                "INSERT INTO aluno VALUES (1, 20260001);\n"
                "SELECT * FROM aluno;\n",
            )
            self.assertEqual(out, ["OK", "OK 1", "1|20260001", "(1 linha)"])
            self.assertEqual(
                self.run_cli(path, "SELECT * FROM aluno;"), ["1|20260001", "(1 linha)"]
            )

    def test_missing_table_refused(self):
        with tempfile.TemporaryDirectory() as d:
            out = self.run_cli(os.path.join(d, "x.db"), "SELECT * FROM nada;")
            self.assertEqual(out, ["ERRO: tabela inexistente: nada"])


if __name__ == "__main__":
    unittest.main()
