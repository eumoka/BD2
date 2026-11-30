# NOTES: decisões e como cada módulo funciona

## Decisão de projeto mais difícil: como desfazer no ROLLBACK

A parte mais difícil foi decidir como o `ROLLBACK` desfaz uma transação. Havia duas
opções: ler o log do disco ou usar uma lista guardada na memória. Escolhi a lista em
memória, porque o minidb roda uma transação por vez e assim é mais simples. O que
fica de fora é a recuperação depois de uma queda, porque a lista se perde (isso é o
tópico 3).

## Visão geral da arquitetura (de baixo para cima)

```
 SQL ─► Tokenizador ─► Parser ─► Catálogo   <- M4
        |
   Executor (SeqScan / IndexScan / Filter)  <- M5
        |
   TransactionManager + log                 <- M6 (tópico 2)
        |
   BPlusTree      HeapFile          <- M3 (índice)   M1+M2 (tabela)
        \          /
        BufferPool                  <- M2: cache de páginas em memória
            |
        DiskManager                 <- M1: lê/escreve páginas de 4096 bytes
            |
        arquivo .db no disco
```

Cada camada só conhece a de baixo. O índice e a tabela nunca tocam o arquivo:
pedem páginas ao `BufferPool`, que decide quando ir ao disco.

Ideia central: **o disco só lê e escreve blocos inteiros**. Por isso tudo é
organizado em páginas de tamanho fixo (`PAGE_SIZE = 4096`).

---

## M1: Página e arquivo de dados

**Problema:** guardar registros em um arquivo e achá-los depois.

**Solução:** o arquivo é uma sequência de páginas de 4096 bytes. A página `i` fica
no offset `i * 4096` (`DiskManager`). Cada página guarda registros de tamanho fixo.

**Layout da página (`storage/page.py`):**

```
[record_size:u16][capacity:u16][count:u16][bitmap][slot 0][slot 1]...
```

- `capacity` = maior `n` tal que `6 + ceil(n/8) + n*record_size <= 4096`.
- O **bitmap** tem 1 bit por slot (1 = ocupado). Apagar = zerar o bit.
- **RID** = (página, slot): o "endereço" de um registro. É o que o índice guarda.

**Por que tamanho fixo?** O slot `k` está sempre em `base + k*record_size`, sem
precisar de diretório. Custo: desperdício e sem VARCHAR (tópico 7 resolve).

**`RecordCodec`:** converte tupla Python <-> bytes com `struct`
(ex.: `"<i20s"` = int de 4 bytes + texto de 20 bytes).

**`HeapFile`:** conjunto de páginas de uma tabela. `insert` usa uma lista em
memória de páginas com espaço livre (reconstruída ao abrir o arquivo);
`scan` percorre página a página.

---

## M2: Cache de páginas (BufferPool)

**Problema:** ler do disco é ordens de grandeza mais lento que memória.

**Solução:** manter até `capacity` páginas em memória (`frames`).

- **`fetch_page(id)`**: se está no cache = *hit*; senão = *miss*: abre espaço e lê.
- **pin / unpin:** quem usa a página a "fixa" (`pin_count++`) e solta com
  `unpin_page`. Página fixada **nunca é expulsa**. Se todas estão fixadas,
  `BufferPoolFullError`.
- **dirty:** `unpin_page(id, dirty=True)` avisa que a página mudou. Só páginas
  sujas são gravadas, e apenas quando expulsas ou no `flush`.
- **LRU:** um `OrderedDict`; cada acesso move a página para o fim. Expulsa-se a
  primeira não fixada (a menos recentemente usada).

**`with pool.use(id) as page:`** fixa a página e a solta ao sair do bloco, mesmo
com erro. É o jeito normal de usar o pool: evita esquecer o `unpin_page`.
(`pool.create()` faz o mesmo para uma página nova.)

**Por que vazar pin é bug grave:** a página nunca sai do cache e, com poucos
frames, o pool trava. Os testes usam pool de 1 frame para pegar esse erro.

**Gancho futuro (M6/M7):** hoje o pool grava páginas sujas sem consultar log.
Para o WAL funcionar, ele precisará garantir "log antes da página".

---

## M3: Árvore B+

**Problema:** achar uma chave sem varrer a tabela inteira (`O(n)`).

**Solução:** árvore B+ guardada em páginas (`index/`). Cada nó ocupa 1 página.

**Estrutura:**
- **Folha:** `n` pares (chave, RID), ordenados, mais `next_leaf` (página da folha à
  direita). As folhas formam uma lista encadeada = varredura por faixa barata.
- **Interno:** `n` chaves e `n+1` filhos. Só guia a busca; não guarda RIDs.
- Todas as folhas ficam na **mesma profundidade**.

**Regra de descida:** no nó interno, vai ao filho `bisect_right(keys, k)`.
Filho `j` contém chaves em `[keys[j-1], keys[j])`.

**Busca:** desce da raiz até a folha, depois busca binária na folha.
Custo = altura (poucas páginas). Com 4 KB: ~292 chaves/folha e ~340/nó interno,
então 2 níveis já indexam dezenas de milhares de chaves.

**Inserção e divisão:** insere na folha. Se passar de `max` chaves:
- **Folha:** divide ao meio; o filho direito recebe a metade superior; a primeira
  chave do direito **sobe como cópia** (continua na folha).
- **Interno:** divide ao meio; a chave do meio **sobe e sai** do nível.
- A divisão pode propagar até a raiz; se a raiz divide, cria-se nova raiz e a árvore
  cresce **por cima** (por isso a altura é sempre igual em todas as folhas).

**Página 0 = meta:** guarda magic, página da raiz e as ordens (`max_leaf`,
`max_internal`). A raiz muda quando divide, então precisa ser persistida.
Ao reabrir, a ordem vem da meta.

**Decisões:**
- Chaves inteiras **únicas** (`DuplicateKeyError`). Simplifica M4 (igualdade).
- `max_*_keys` configuráveis para os testes forçarem divisões com poucos dados.
- Nós são desserializados inteiros a cada acesso (simples, mais lento).
- `check_invariants()` verifica ordem, limites do pai, profundidade única e o
  encadeamento das folhas; é a principal rede de segurança dos testes.
- `delete` é só a remoção simples da chave na folha (entrou com o M6, para o
  `ROLLBACK`). Fusão e redistribuição de nós **não** existem (é o tópico 4).

---

## M4: Parser e catálogo

**Problema:** transformar o texto `INSERT INTO aluno VALUES (1, 'ana');` em algo
que o programa entenda, e saber quais tabelas existem.

**Tokenizador** (`sql/tokenizer.py`): lê caractere a caractere e produz tokens
`(tipo, valor, posição)`: `KEYWORD`, `IDENT`, `NUMBER`, `STRING`, `PUNCT`.
Palavras-chave ficam em maiúsculas, identificadores em minúsculas. Comentários
`--` são ignorados. Aspas sem fechar levantam `SQLError` com a posição.

**Parser** (`sql/parser.py`): descida recursiva, uma função por regra da gramática.
Produz dataclasses: `CreateTable`, `Insert`, `Select` (com `where=(coluna, valor)`),
`Begin`, `Commit`, `Rollback`. `split_statements` separa os comandos por `;`.
Erro em um comando não impede os seguintes; erro de tokenização aborta o script
inteiro antes de executar qualquer coisa.

**Catálogo** (`catalog.py`): página 0 = cabeçalho (`MDB1`), **página 1 = catálogo**
(`[tamanho:u32][JSON]`). É relido ao abrir o arquivo. Tabela inexistente é recusada
(`catalog.get`) **antes** de tocar nos dados.

**Decisões:**
- Tipos: `INT` (8 bytes) e `TEXT` (32 bytes fixos). VARCHAR é o tópico 7.
- A **primeira coluna, se INT, é chave única e ganha índice B+** automaticamente.
- Os dados de cada tabela ficam em arquivos próprios (`dados.db.<tabela>.heap` e
  `.idx`); o `dados.db` guarda só o catálogo. Foi a forma de reaproveitar o
  `HeapFile` do M2 sem mudar o formato das páginas.

---

## M5: Executor (modelo iterador)

**Ideia:** cada operador é um objeto com `open()`, `next()` e `close()`.
`next()` devolve **uma linha** por chamada e `None` no fim. Operadores se encaixam.

- `SeqScan`: varredura sequencial (todas as páginas da tabela).
- `IndexScan`: desce na árvore B+, pega o RID e lê só aquela linha.
- `Filter`: puxa linhas do filho e deixa passar as que satisfazem o predicado.

`plan_select` escolhe o plano: `WHERE` de igualdade na coluna indexada = `IndexScan`;
qualquer outro `WHERE` = `Filter(SeqScan)`; sem `WHERE` = `SeqScan`.
Um teste mostra que o índice lê menos páginas do disco que a varredura.

---

## M6: Transações (tópico 2)

**Pergunta da banca: o que precisou mudar no minidb?**

1. **Parser:** passou a reconhecer `BEGIN`, `COMMIT`, `ROLLBACK` (já em M4).
2. **`transaction.py` (novo):** `TransactionManager` guarda a transação ativa e
   escreve o **log**.
3. **`database.py` (novo):** todo `INSERT` registra no log o RID, o valor antes e
   o valor depois. Fora de `BEGIN`, cada comando é uma transação própria (autocommit).
4. **`BPlusTree.delete` (novo):** o `ROLLBACK` precisa tirar a chave do índice.
5. **`CREATE TABLE` é recusado dentro de transação** (o catálogo não tem desfazer).

**O log** (`<arquivo>.log`) é texto, uma linha JSON por evento:
`BEGIN`, `INSERT` (com `table`, `rid`, `before`, `after`), `COMMIT`, `ROLLBACK`.

**COMMIT:** grava o marcador, força o log para o disco (`fsync`) e só então
responde. Em seguida descarrega as páginas de dados (`flush`).

**ROLLBACK:** percorre as mudanças da transação **do fim para o começo** e desfaz
cada uma: um `INSERT` é desfeito apagando a linha (pelo RID) **e** a chave do índice.
Se o programa fecha com transação aberta, ela é desfeita.

**Por que do fim para o começo?** Para voltar ao estado exato anterior, desfaz-se
na ordem inversa em que as mudanças foram feitas.

**Limites (assumidos):**
- Uma transação por vez, sem concorrência (isso é o tópico 8).
- **Sem recuperação após queda** (`kill -9`): o `BufferPool` pode gravar uma página
  suja antes do `COMMIT`, e o log não é consultado na partida. Isso é o tópico 3
  (WAL e refazer/desfazer). A regra "log antes da página" não está implementada.
- O valor `before` só tem conteúdo em `UPDATE`/`DELETE` (tópico 4); no `INSERT` é
  `null`. O formato do log já o prevê.

---

## Perguntas para treinar (estilo banca)

1. Por que a página tem tamanho fixo e por que 4096?
2. O que acontece se você esquecer de chamar `unpin_page`?
3. Quando uma página suja vai para o disco? E se o programa morrer antes?
4. Por que na divisão de folha a chave sobe como cópia, e no interno não?
5. Por que a árvore B+ cresce pela raiz e não pelas folhas?
6. Por que o índice guarda RID e não o registro?
7. Em `bisect_right`, o que muda se usar `bisect_left` na descida?
8. Por que o catálogo é checado antes de tocar nos dados?
9. Como o `Filter` consegue funcionar sem saber se o filho é `SeqScan` ou `IndexScan`?
10. Por que o `ROLLBACK` desfaz na ordem inversa?
11. O que garante que um `COMMIT` sobrevive a uma queda? E o que **não** garante?
12. Por que o `ROLLBACK` de um `INSERT` precisa mexer no índice e não só na tabela?
13. Por que `COMMIT` faz `fsync` do log, e não só `write`?
