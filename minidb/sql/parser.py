"""M4: parser (descida recursiva). Transforma tokens em uma árvore sintática."""
from dataclasses import dataclass

from ..errors import SQLError
from .tokenizer import IDENT, KEYWORD, NUMBER, PUNCT, STRING, Token


@dataclass
class CreateTable:
    name: str
    columns: list[tuple[str, str]]  # (nome, "INT" | "TEXT")


@dataclass
class Insert:
    table: str
    values: list


@dataclass
class Select:
    table: str
    where: tuple[str, object] | None  # (coluna, valor): só igualdade


@dataclass
class Begin:
    pass


@dataclass
class Commit:
    pass


@dataclass
class Rollback:
    pass


def split_statements(tokens: list[Token]) -> list[list[Token]]:
    """Separa a lista de tokens nos comandos delimitados por ';'."""
    groups: list[list[Token]] = [[]]
    for tok in tokens:
        if tok.kind == PUNCT and tok.value == ";":
            groups.append([])
        else:
            groups[-1].append(tok)
    return [g for g in groups if g]


def parse_statement(tokens: list[Token]):
    parser = _Parser(tokens)
    stmt = parser.statement()
    if parser.peek() is not None:
        raise SQLError(f"texto inesperado após o comando: {parser.peek().value!r}")
    return stmt


class _Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.i = 0

    def peek(self) -> Token | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def next(self) -> Token:
        tok = self.peek()
        if tok is None:
            raise SQLError("o comando terminou antes do esperado")
        self.i += 1
        return tok

    def expect(self, kind: str, value=None) -> Token:
        tok = self.next()
        if tok.kind != kind or (value is not None and tok.value != value):
            raise SQLError(f"esperava {value or kind}, encontrei {tok.value!r}")
        return tok

    def accept(self, kind: str, value) -> bool:
        tok = self.peek()
        if tok is not None and tok.kind == kind and tok.value == value:
            self.i += 1
            return True
        return False

    def statement(self):
        tok = self.next()
        if tok.kind != KEYWORD:
            raise SQLError(f"comando inválido: {tok.value!r}")
        if tok.value == "CREATE":
            return self.create_table()
        if tok.value == "INSERT":
            return self.insert()
        if tok.value == "SELECT":
            return self.select()
        if tok.value == "BEGIN":
            return Begin()
        if tok.value == "COMMIT":
            return Commit()
        if tok.value == "ROLLBACK":
            return Rollback()
        raise SQLError(f"comando inválido: {tok.value!r}")

    def create_table(self) -> CreateTable:
        self.expect(KEYWORD, "TABLE")
        name = self.expect(IDENT).value
        self.expect(PUNCT, "(")
        columns = []
        while True:
            col = self.expect(IDENT).value
            typ = self.next()
            if typ.kind != KEYWORD or typ.value not in ("INT", "TEXT"):
                raise SQLError(f"tipo inválido: {typ.value!r} (use INT ou TEXT)")
            columns.append((col, typ.value))
            if not self.accept(PUNCT, ","):
                break
        self.expect(PUNCT, ")")
        return CreateTable(name, columns)

    def literal(self):
        tok = self.next()
        if tok.kind not in (NUMBER, STRING):
            raise SQLError(f"esperava um número ou texto, encontrei {tok.value!r}")
        return tok.value

    def insert(self) -> Insert:
        self.expect(KEYWORD, "INTO")
        table = self.expect(IDENT).value
        self.expect(KEYWORD, "VALUES")
        self.expect(PUNCT, "(")
        values = [self.literal()]
        while self.accept(PUNCT, ","):
            values.append(self.literal())
        self.expect(PUNCT, ")")
        return Insert(table, values)

    def select(self) -> Select:
        self.expect(PUNCT, "*")
        self.expect(KEYWORD, "FROM")
        table = self.expect(IDENT).value
        where = None
        if self.accept(KEYWORD, "WHERE"):
            col = self.expect(IDENT).value
            self.expect(PUNCT, "=")
            where = (col, self.literal())
        return Select(table, where)
