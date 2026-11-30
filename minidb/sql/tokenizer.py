"""M4: tokenizador. Transforma o texto SQL em uma lista de tokens."""
from typing import NamedTuple

from ..errors import SQLError

KEYWORDS = {
    "CREATE", "TABLE", "INSERT", "INTO", "VALUES", "SELECT", "FROM", "WHERE",
    "BEGIN", "COMMIT", "ROLLBACK", "INT", "TEXT",
}  # fmt: skip

KEYWORD, IDENT, NUMBER, STRING, PUNCT = "KEYWORD", "IDENT", "NUMBER", "STRING", "PUNCT"


class Token(NamedTuple):
    kind: str
    value: object
    pos: int  # posição no texto, para mensagens de erro


def tokenize(text: str) -> list[Token]:
    tokens: list[Token] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif text.startswith("--", i):  # comentário até o fim da linha
            while i < n and text[i] != "\n":
                i += 1
        elif c in "'\"":
            end = text.find(c, i + 1)
            if end == -1:
                raise SQLError(f"aspas não fechadas na posição {i}")
            tokens.append(Token(STRING, text[i + 1 : end], i))
            i = end + 1
        elif c.isdigit() or (c == "-" and i + 1 < n and text[i + 1].isdigit()):
            j = i + 1
            while j < n and text[j].isdigit():
                j += 1
            tokens.append(Token(NUMBER, int(text[i:j]), i))
            i = j
        elif c.isalpha() or c == "_":
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            word = text[i:j]
            if word.upper() in KEYWORDS:
                tokens.append(Token(KEYWORD, word.upper(), i))
            else:
                tokens.append(Token(IDENT, word.lower(), i))
            i = j
        elif c in "(),;*=":
            tokens.append(Token(PUNCT, c, i))
            i += 1
        else:
            raise SQLError(f"caractere inesperado {c!r} na posição {i}")
    return tokens
