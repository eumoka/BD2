import os
import tempfile
import unittest

from minidb.catalog import Catalog
from minidb.errors import SQLError
from minidb.sql import (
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


def parse(sql):
    return parse_statement(tokenize(sql))


class TokenizerTests(unittest.TestCase):
    def test_kinds(self):
        toks = tokenize("INSERT INTO aluno VALUES (1, 'ana');")
        self.assertEqual(
            [t.kind for t in toks],
            ["KEYWORD", "KEYWORD", "IDENT", "KEYWORD", "PUNCT", "NUMBER",
             "PUNCT", "STRING", "PUNCT", "PUNCT"],
        )  # fmt: skip
        self.assertEqual(toks[7].value, "ana")

    def test_keywords_case_insensitive_and_idents_lowercased(self):
        toks = tokenize("select * FROM Aluno")
        self.assertEqual(toks[0].value, "SELECT")
        self.assertEqual(toks[3].value, "aluno")

    def test_negative_number_and_double_quotes(self):
        toks = tokenize('-5 "oi"')
        self.assertEqual([t.value for t in toks], [-5, "oi"])

    def test_comment_ignored(self):
        self.assertEqual(len(tokenize("BEGIN; -- comentário\nCOMMIT;")), 4)

    def test_unbalanced_quote_is_clear_error(self):
        with self.assertRaisesRegex(SQLError, "aspas não fechadas"):
            tokenize("INSERT INTO t VALUES ('abc);")

    def test_unexpected_character(self):
        with self.assertRaisesRegex(SQLError, "caractere inesperado"):
            tokenize("SELECT # FROM t")

    def test_split_statements(self):
        groups = split_statements(tokenize("BEGIN; COMMIT;;ROLLBACK"))
        self.assertEqual(len(groups), 3)


class ParserTests(unittest.TestCase):
    def test_create_table(self):
        self.assertEqual(
            parse("CREATE TABLE aluno (id INT, nome TEXT)"),
            CreateTable("aluno", [("id", "INT"), ("nome", "TEXT")]),
        )

    def test_insert(self):
        self.assertEqual(
            parse("INSERT INTO aluno VALUES (1, 'ana')"), Insert("aluno", [1, "ana"])
        )

    def test_select_all_and_where(self):
        self.assertEqual(parse("SELECT * FROM aluno"), Select("aluno", None))
        self.assertEqual(
            parse("SELECT * FROM aluno WHERE id = 7"), Select("aluno", ("id", 7))
        )

    def test_transaction_commands(self):
        self.assertEqual(parse("BEGIN"), Begin())
        self.assertEqual(parse("COMMIT"), Commit())
        self.assertEqual(parse("ROLLBACK"), Rollback())

    def test_errors(self):
        for bad in (
            "DROP TABLE x",
            "SELECT FROM t",
            "CREATE TABLE t (a FLOAT)",
            "INSERT INTO t VALUES (1,",
            "SELECT * FROM t WHERE a > 1",
            "BEGIN BEGIN",
            "",
        ):
            with self.subTest(bad), self.assertRaises(SQLError):
                parse(bad)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "c.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_persists_across_reopen(self):
        cat = Catalog(self.path)
        cat.create_table("aluno", [("id", "INT"), ("nome", "TEXT")])
        cat.close()
        cat = Catalog(self.path)
        self.assertEqual(cat.get("aluno").columns, (("id", "INT"), ("nome", "TEXT")))
        cat.close()

    def test_catalog_lives_in_page_1(self):
        cat = Catalog(self.path)
        cat.create_table("t", [("a", "INT")])
        cat.close()
        with open(self.path, "rb") as f:
            raw = f.read()
        self.assertEqual(raw[:4], b"MDB1")  # página 0
        self.assertIn(b'"t"', raw[4096:8192])  # página 1

    def test_unknown_table_refused(self):
        cat = Catalog(self.path)
        with self.assertRaisesRegex(SQLError, "tabela inexistente"):
            cat.get("nada")
        cat.close()

    def test_duplicate_table_and_columns(self):
        cat = Catalog(self.path)
        cat.create_table("t", [("a", "INT")])
        with self.assertRaises(SQLError):
            cat.create_table("t", [("a", "INT")])
        with self.assertRaises(SQLError):
            cat.create_table("u", [("a", "INT"), ("a", "TEXT")])
        cat.close()

    def test_not_a_minidb_file(self):
        with open(self.path, "wb") as f:
            f.write(b"x" * 8192)
        with self.assertRaisesRegex(SQLError, "não é um banco"):
            Catalog(self.path)


if __name__ == "__main__":
    unittest.main()
