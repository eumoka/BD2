-- Demo do minidb: tabela, transacao com ROLLBACK e transacao com COMMIT
CREATE TABLE aluno (id INT, nome TEXT);
INSERT INTO aluno VALUES (1, 'ana');
BEGIN;
INSERT INTO aluno VALUES (2, 'bia');
INSERT INTO aluno VALUES (3, 'caio');
SELECT * FROM aluno;
ROLLBACK;
SELECT * FROM aluno;
BEGIN;
INSERT INTO aluno VALUES (4, 'duda');
COMMIT;
SELECT * FROM aluno;
