# Estado da frente "sonda de esquecimento"

Roteiro e regras de método: [issue 1](https://github.com/lab-deboras-corporation/experimento-del-lgpd/issues/1). Uma fase por vez; a sessão não mescla.

## Onde estamos

| Fase | Situação |
|---|---|
| 0 | **Fechada.** Régua no [PR 3](https://github.com/lab-deboras-corporation/experimento-del-lgpd/pull/3); workflow, executor e [resultado](fase-0/resultado.md) no [PR 5](https://github.com/lab-deboras-corporation/experimento-del-lgpd/pull/5); dados da confirmação no [PR 6](https://github.com/lab-deboras-corporation/experimento-del-lgpd/pull/6). [Execução que conta](https://github.com/lab-deboras-corporation/experimento-del-lgpd/actions/runs/51490471131) e [confirmação no `main`](https://github.com/lab-deboras-corporation/experimento-del-lgpd/actions/runs/51543054399) |
| 1 | **Fechada.** Régua no [PR 7](https://github.com/lab-deboras-corporation/experimento-del-lgpd/pull/7); [resultado](fase-1/resultado.md) no [PR 8](https://github.com/lab-deboras-corporation/experimento-del-lgpd/pull/8): em 1 milhão de linhas, a marca basta para deixar resto em 19 ou 20 de 20; a posição na página prevê o que sobra; a "geração morta" foi descartada; o 1 de 20 continua sem causa. [Execução](https://github.com/lab-deboras-corporation/experimento-del-lgpd/actions/runs/51605517974), 20 de 20 válidas |
| 2 | **Fechada.** Régua no [PR 10](https://github.com/lab-deboras-corporation/experimento-del-lgpd/pull/10); [resultado](fase-2/resultado.md) no [PR 12](https://github.com/lab-deboras-corporation/experimento-del-lgpd/pull/12): em 100 mil linhas e com `VACUUM FULL`, a política diária de 7 zerou em 6 ciclos e a semanal de 7, em 9 a 13; com `VACUUM`, nenhum repositório zerou até o ciclo 16. [Execução](https://github.com/lab-deboras-corporation/experimento-del-lgpd/actions/runs/51765916964), 10 de 10 válidas; na semente 21, pela leitura da régua decidida na [issue 11](https://github.com/lab-deboras-corporation/experimento-del-lgpd/issues/11) |
| 3 | **Resultado em revisão, no [PR 15](https://github.com/lab-deboras-corporation/experimento-del-lgpd/pull/15).** Régua no [PR 14](https://github.com/lab-deboras-corporation/experimento-del-lgpd/pull/14); [resultado](fase-3/resultado.md): em 100 mil linhas, a réplica em dia não guardou nenhuma sonda que o primário não guardasse; atrasada, guardou as 20 de 20; com um checkpoint no meio do `VACUUM`, a tabela dela zerou e a do primário não. 15 de 15 válidas, em três execuções do Actions ([1](https://github.com/lab-deboras-corporation/experimento-del-lgpd/actions/runs/51822855823), [2](https://github.com/lab-deboras-corporation/experimento-del-lgpd/actions/runs/51833098250), [3](https://github.com/lab-deboras-corporation/experimento-del-lgpd/actions/runs/51838100169)); duas tentativas pararam por defeito do executor e foram repetidas |
| 4 | Não começou |

**O que falta na fase 3:** a revisão e o merge do resultado pela responsável, e a decisão dela sobre a linha proposta para a seção 8 do artigo. A fase 4, do tombstone no Kafka, só começa depois, pela régua.

**O que a fase 0 deixou para a fase 1:**

- 1 milhão de linhas coube no runner nas duas rodadas (2 h 19 min e 2 h 32 min, contra o limite de 5 h 30 min), e a `pageinspect` 1.13 está na imagem.
- Com a mesma semente, o resto na tabela se repete. Só semente diferente dá amostra nova.
- A posição da linha na página prevê as seis contagens de resto da fase 0 (`fase-1/previsao-fase-0.py`). A conta foi feita depois do resultado; a fase 1 a testou com dados novos e a confirmou.

**Decisões em aberto, que não travam a fase 1:** publicar as migrações originais ([issue 2](https://github.com/lab-deboras-corporation/experimento-del-lgpd/issues/2)) e a errata do README do pacote ([issue 4](https://github.com/lab-deboras-corporation/experimento-del-lgpd/issues/4)).

**Testes do executor, que não contam como rodada:** feitos no contêiner da sessão com a semente 8 e 10 ou 20 mil linhas, para achar defeito no executor antes da primeira rodada. A imagem usada foi equivalente à de `publico/scripts/imagem/` (mesma base, mesmo pacote do `pg_repack`), porque o build daqui não tem DNS. O `Dockerfile` como publicado só é montado no Actions.

## Ambiente da sessão, antes de começar

Conferido em 23/12/2026 (horário de Brasília), num contêiner de nuvem. É onde o código é escrito; as rodadas que valem acontecem no runner do Actions, que registra o próprio ambiente.

| Item | Encontrado |
|---|---|
| Sistema | Ubuntu 24.04.5, kernel 6.18.44, x86_64, 4 CPUs, 15 GiB de memória, 60 GB livres em disco |
| Python | 3.13.18 (`python3`); 3.11 e 3.12 também instalados |
| PostgreSQL | 16.16, cliente e servidor; o cluster `16/main` existe e estava parado |
| Docker | **Não estava rodando.** Cliente 29.10.1 e Compose 5.8.1 instalados; o daemon sobe com `dockerd` (testado e desligado em seguida) |
| `pageinspect` | **Disponível**, versão 1.12: `CREATE EXTENSION` funcionou num cluster 16 descartável |
| `vector` e `pg_repack` | Não disponíveis no Postgres local |

Consequências:

- O Postgres local é o 16, e o artigo usou o 18.7. Nenhuma medida sai do Postgres local.
- A `pageinspect` foi conferida só no 16 local. Na imagem do 18.7, que é a que a fase 1 vai usar, a conferência faz parte da régua da fase 0.
- A rede da sessão recusava `apt.postgresql.org` e `pkg-containers.githubusercontent.com`, de onde a imagem de `publico/scripts/imagem/` baixa pacotes e camadas. A responsável liberou os dois. Mesmo assim, o `docker build` daqui não resolve nomes, e o `Dockerfile` como publicado só é montado no Actions.

Conferência feita na leitura, antes de qualquer mudança: `sha256sum -c` passou em todos os arquivos do `SHA256SUMS`, e nenhum arquivo do pacote está fora da lista.

## Decisão tomada: qual ensaio a fase 0 roda

Decidida pela responsável em 23/12/2026: **opção A**. A fase 0 roda o `ensaio-1m-vetor.sh`, sem mudança, sobre a imagem de `publico/scripts/imagem/`.

**O `ensaio-computador-comum.sh` não roda só com o pacote público.** Ele depende de seis migrações internas (V001 a V006 do esquema de `candidato_doc`), que não estão no pacote. Por causa disso, fica sem teste nesta frente:

- **limpeza com `pg_repack`**: a extensão é criada na imagem, mas nenhuma tabela é reescrita com ela;
- **cifragem por pessoa**: a base cifrada, o descarte da chave e o custo de leitura;
- **partição**: a tabela em 32 partições e a limpeza partição por partição.

As migrações não serão reconstruídas a partir dos scripts: o esquema seria inventado, e um verde não provaria que o pacote publicado roda. Publicar as originais está em aberto na [issue 2](https://github.com/lab-deboras-corporation/experimento-del-lgpd/issues/2), que não trava a fase 1.

## O que a leitura do pacote já mostrou, antes da rodada

Uma revisão da régua por agentes de IA, com testes de shell e sem banco, achou três limites do `ensaio-1m-vetor.sh`. A régua já conta com eles, e o script não muda:

- **No Linux, ele não esquece ninguém se os ids forem UUID, como manda o `publico/README.md`.** O `UPDATE` com 10.000 ids vira um argumento de 390 KB, e o limite do Linux é 128 KiB. A execução relatada no README foi num Mac. A fase 0 usa ids de 10 caracteres. O README do pacote só muda com decisão da responsável, pedida na [issue 4](https://github.com/lab-deboras-corporation/experimento-del-lgpd/issues/4).
- **Ele termina com código 0 mesmo se o `UPDATE` ou os dois VACUUM falharem.** A régua exige prova de que cada um rodou.
- **As instruções de subida do README não servem para a imagem de `publico/scripts/imagem/`**, que não inicializa o banco sozinha.
