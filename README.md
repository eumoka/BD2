# BD2 — minidb

Um sistema gerenciador de banco de dados pequeno, construído do zero em Python,
para entender o que acontece entre escrever uma consulta e receber o resultado.

## Módulos

| # | Módulo | Estado |
|---|--------|--------|
| M1 | Página e arquivo de dados (registros de tamanho fixo) | feito |
| M2 | Cache de páginas (pin/unpin, página suja, LRU) | feito |
| M3 | Árvore B+ (busca, inserção, divisão de nó) | feito |
| M4 | Parser e catálogo (`CREATE TABLE`, `INSERT`, `SELECT ... WHERE =`) | feito |
| M5 | Executor (modelo iterador, varredura sequencial e por índice) | feito |
| M6 | Transações (`BEGIN`, `COMMIT`, `ROLLBACK`, log antes/depois) | feito (tópico 2) |
| M7 | Recuperação (WAL, refazer/desfazer) | fora do escopo |

Decisões e explicações de cada módulo: [NOTES.md](NOTES.md).

## Uso

```bash
python -m minidb dados.db < consultas.sql
```

```sql
CREATE TABLE aluno (id INT, matricula INT);
INSERT INTO aluno VALUES (1, 20260001);
BEGIN;
INSERT INTO aluno VALUES (2, 20260002);
ROLLBACK;
SELECT * FROM aluno;   -- 1|20260001 e (1 linha)
```

Arquivos gerados: `dados.db` (catálogo), `dados.db.<tabela>.heap` (linhas),
`dados.db.<tabela>.idx` (índice B+) e `dados.db.log` (log de transações).

## Estrutura

```
minidb/
  storage/   page.py  disk.py  buffer.py  heap.py  record.py   (M1, M2)
  index/     node.py  bptree.py                                (M3)
  sql/       tokenizer.py  parser.py                           (M4)
  catalog.py table.py executor.py                              (M4, M5)
  transaction.py  database.py  __main__.py                     (M6)
tests/
```

## Testes

```bash
python -m unittest discover -v
```
