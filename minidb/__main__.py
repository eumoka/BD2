"""Uso: python -m minidb dados.db < consultas.sql"""
import sys

from .database import Database


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("uso: python -m minidb ARQUIVO.db < consultas.sql", file=sys.stderr)
        return 2
    sys.stdin.reconfigure(encoding="utf-8-sig")  # ignora a marca BOM, se houver
    sys.stdout.reconfigure(encoding="utf-8")
    with Database(argv[1]) as db:
        for line in db.run(sys.stdin.read()):
            print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
