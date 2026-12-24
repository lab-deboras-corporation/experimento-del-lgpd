# Fase 0: o pacote publicado roda fora de onde nasceu?

**Em parte.** O `ensaio-1m-vetor.sh` roda num runner público do GitHub Actions, sem mudança, na imagem de `publico/scripts/imagem/`, mas precisa de cinco adaptações em volta dele. O `ensaio-computador-comum.sh` não roda só com o pacote.

As cinco execuções que decidem a fase passaram nos sete critérios da [régua](../../publico/regua.md): **a fase passa**. A escala de 1 milhão de linhas coube no runner.

Rodada de 24/12/2026 (UTC), [execução 51490471131](https://github.com/lab-deboras-corporation/experimento-del-lgpd/actions/runs/51490471131), commit `41d4f14`. É a primeira execução completa do workflow e, pela régua, a que conta. Não houve outra tentativa. Todos os dados são sintéticos.

## O que não funciona só com o pacote

1. **As instruções com UUID não esquecem ninguém no Linux.** O `UPDATE` com 10.000 UUIDs vira um argumento de 390 KB, e o limite é 128 KiB. O script segue e termina com código 0. Isto foi visto antes da rodada, em testes de shell com `psql` e `docker` simulados; nenhuma das seis execuções usou UUID. A errata está em aberto na [issue 4](https://github.com/lab-deboras-corporation/experimento-del-lgpd/issues/4).
2. **As instruções de subida do banco são para outra imagem.** A de `imagem/` não se inicializa sozinha.
3. **O `ensaio-computador-comum.sh` depende de seis migrações internas** ([issue 2](https://github.com/lab-deboras-corporation/experimento-del-lgpd/issues/2)). Ficaram sem teste a limpeza com `pg_repack`, a cifragem e a partição.

## As adaptações

O verde quer dizer "roda com estas adaptações", as cinco previstas na régua:

1. ids de 10 caracteres no lugar de UUID;
2. gerador com o número de linhas e a semente como parâmetros;
3. inicialização do banco feita pelo executor;
4. log do servidor mais detalhado;
5. desvio na chamada do `python3`, que entrega os mesmos bytes a uma segunda leitura, a do controle negativo. O script e o `sonda.py` não mudaram, mas a chamada entre eles foi interceptada.

Código que não veio do pacote, em `sonda/fase-0/`, salvo o último:

| Arquivo | Papel |
|---|---|
| `rodar.sh` | uma execução: banco, carga, ensaio e registro |
| `gerar.py` e `carga.py` | os passos 2 e 3 do README do pacote, com as adaptações 1 e 2 |
| `desvio/python3` | a adaptação 5 |
| `conferir.py` | compara a execução com os critérios 2 a 7 |
| `integridade.sh` | critério 1 |
| `requisitos.txt` | versões do numpy e do psycopg |
| `.github/workflows/fase-0.yml` | os seis jobs |

## As cinco execuções de 100 mil linhas

Sondas com resto, de 20. Em todas as leituras, inclusive as do WAL, os 5 controles positivos foram achados, então nenhuma ficou "sem conclusão".

| Semente | Tabela, depois do VACUUM | Índice, depois do VACUUM | WAL, depois do VACUUM | Tabela, índice e WAL, depois do VACUUM FULL |
|---|---|---|---|---|
| 1 | 2 | 0 | 20 | 0, 0, 0 |
| 2 | 6 | 0 | 20 | 0, 0, 0 |
| 3 | 4 | 0 | 20 | 0, 0, 0 |
| 4 | 6 | 0 | 20 | 0, 0, 0 |
| 5 | 4 | 0 | 20 | 0, 0, 0 |

Antes do esquecimento e depois do `UPDATE`, foram 20 de 20 nos três lugares, nas cinco. **O controle negativo deu 0 de 20 em todas as 60 leituras.**

Na tabela e no índice, o desenho é o que o artigo descreve: anular não apaga, o VACUUM limpa o índice e deixa resto na tabela, e a reescrita zera os dois. No WAL, o artigo (seção 5.2) atribui a contagem a quanto WAL se escreveu depois, e não ao método de limpeza. Por essa leitura, que esta fase não testou, o zero depois do VACUUM FULL vem da reciclagem dos segmentos e vale só para esta configuração.

O resto na tabela variou de 2 a 6 entre execuções com os mesmos parâmetros e sementes diferentes; a CPU do runner também variou. **Estas contagens não se comparam com as do artigo:** aqui são 10% de 100 mil linhas; lá, 1% de 5 milhões.

## Capacidade: 1 milhão de linhas

**Cabe.** O ensaio inteiro levou 2 h 18 min 36 s, contra o limite de 5 h 30 min, com os critérios 3 a 6 cumpridos. A escala da fase 1 fica em 1 milhão.

É uma execução só (semente 6, 1% esquecido), e as contagens não sustentam conclusão: depois do VACUUM, 7 de 20 na tabela, 0 no índice e 17 no WAL; depois do VACUUM FULL, 0 nos três.

**O registro desta execução ficou incompleto, o que descumpre o "registro obrigatório, em toda execução" da régua.** O artefato foi apagado por engano no GitHub depois da rodada, antes de ser copiado. Isso não muda a aprovação da fase, que depende só das cinco reduzidas.

- **O que resta:** o [log do job](dados/execucao-51490471131/logs-dos-jobs/capacidade.log), com as 12 leituras do script, as linhas do `UPDATE` e do VACUUM, os tempos e a saída da conferência, que não apontou falha.
- **O que se perdeu:** as leituras negativas uma a uma (o log traz o total: 0 em 12); os caminhos dos arquivos que provam o VACUUM FULL; os resumos dos vetores e dos ids; o registro do runner, do Postgres e dos tamanhos; o log do servidor; e a amostragem de disco e memória.
- **Consequência:** a prova do VACUUM FULL e os negativos não podem ser reconferidos; valem pela saída da conferência no log. A folga de disco e de memória em 1 milhão não está publicada.

A régua não prevê repetir por esse motivo. A execução do `main`, depois do merge, usa a mesma semente e terá um registro completo próprio, que não substitui o perdido. Se aparecer uma cópia do artefato, o log permite conferi-la pelo SHA-256: `e67ad57cd66754d7f39fcc30f1676ddf90099443638136813d2b8464525818c2`.

## Tempos

| Execução | Imagem | Carga | Índice | VACUUM | VACUUM FULL | Total do ensaio |
|---|---|---|---|---|---|---|
| Semente 1 | 17 s | 17 s | 129 s | 937 s | 100 s | 1.204 s |
| Semente 2 | 14 s | 24 s | 119 s | 724 s | 105 s | 992 s |
| Semente 3 | 15 s | 17 s | 114 s | 814 s | 101 s | 1.066 s |
| Semente 4 | 15 s | 18 s | 122 s | 809 s | 103 s | 1.072 s |
| Semente 5 | 16 s | 24 s | 118 s | 739 s | 114 s | 1.016 s |
| 1 milhão | 15 s | 125 s | 1.567 s | 4.960 s | 1.559 s | 8.316 s |

O total não inclui a montagem da imagem. Em 1 milhão, o VACUUM levou 3,2 vezes o tempo de construir o índice; o ensaio original deu 3,1.

## Ambiente

Valores registrados nas cinco reduzidas. A execução de 1 milhão usou o mesmo executor, mas o log dela só comprova a imagem do runner, o `vector` 0.8.7, `wal_compression=off` e `full_page_writes=off`.

- **Runner:** `ubuntu-24.04`, imagem 20261129.29.1, 4 CPUs (AMD EPYC 7763 ou 9V74, conforme a execução), 15,6 GiB de memória e 84 GiB de disco livre no começo. O menor disco livre foi 83 GiB, e a menor memória disponível, 12,1 GiB.
- **Versões:** Postgres 18.7, `vector` 0.8.7, `pg_repack` 1.5.3 (iguais às de referência) e `pageinspect` 1.13, pronta para a fase 1; Python 3.12.3 e numpy 2.5.5. Os resumos dos vetores e dos ids estão no `entrada.sha256` de cada execução.
- **Parâmetros:** `fillfactor` 100 (padrão), `full_page_writes=off`, `wal_compression=off`, `wal_level=replica`, `max_wal_size=4GB`, `min_wal_size=80MB`, `checkpoint_timeout=300s`, `shared_buffers=128MB`, `maintenance_work_mem=2GB`, `max_parallel_maintenance_workers=2`, nenhum slot de replicação.
- **VACUUM:** `vacuum (verbose, index_cleanup on) doc` e `vacuum (full) doc`. O primeiro removeu 10.000 versões, com 0 "mortas mas ainda não removíveis" e o corte de remoção 0 transações atrás.
- **Tamanho em 100 mil linhas:** tabela de 112 MiB e índice de 156 MiB.

## O que pode não valer em 5 milhões

- O WAL lido tinha 272 MiB nas reduzidas e cerca de 1,3 GiB em 1 milhão. Em 5 milhões, com `full_page_writes=on` e `pglz`, ele recicla de outro jeito, e o zero depois do VACUUM FULL não se transfere.
- Aqui não há arquivamento, réplica nem backup.
- A tabela só tem id, um booleano e o vetor. A do artigo tem texto e outras colunas, o que muda o desenho da página.

## Dados

- Em `dados/execucao-51490471131/`: os cinco artefatos das reduzidas, como saíram do Actions, os logs dos seis jobs e o resumo original de cada artefato (`artefatos.tsv`). Um workflow temporário copiou os artefatos para este ramo e conferiu cada um com o resumo do GitHub; depois foi removido.
- `dados/SHA256SUMS` lista o resumo de cada arquivo. Para conferir: `cd sonda/fase-0/dados && sha256sum -c SHA256SUMS`.
- Para refazer a conferência de uma execução: `python3 sonda/fase-0/conferir.py CÓPIA_DA_PASTA reduzida`. Ela grava `conferencia.json` na pasta, por isso use uma cópia.
