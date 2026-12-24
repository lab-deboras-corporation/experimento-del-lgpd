# Estado da frente "sonda de esquecimento"

Roteiro e regras de método: [issue 1](https://github.com/lab-deboras-corporation/experimento-del-lgpd/issues/1). Uma fase por vez; a sessão não mescla.

## Onde estamos

| Fase | Situação |
|---|---|
| 0 | Régua escrita em [`publico/regua.md`](../publico/regua.md), à espera do merge. **Nada foi rodado.** |
| 1 a 4 | Não começaram |

**O que falta na fase 0:** mesclar a régua; depois, num segundo PR, o workflow, o `CLAUDE.md` e o resultado em `sonda/fase-0/resultado.md`; por fim, Actions verde no `main`.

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
- A rede da sessão recusava `apt.postgresql.org` e `pkg-containers.githubusercontent.com`, de onde a imagem de `publico/scripts/imagem/` baixa pacotes e camadas. A responsável liberou os dois. A imagem **ainda não foi montada**: isso é critério da régua e espera o merge.

Conferência feita na leitura, antes de qualquer mudança: `sha256sum -c` passou em todos os arquivos do `SHA256SUMS`, e nenhum arquivo do pacote está fora da lista.

## Decisão pendente: qual ensaio a fase 0 roda

A sessão não tem permissão para criar issues, então a decisão fica registrada aqui e no PR da régua, e não numa issue "Decisão:", como o método pede.

O brief pede para subir a imagem de `publico/scripts/imagem/` e rodar o ensaio de computador comum. Isso não é possível só com o que está publicado: `ensaio-computador-comum.sh`, o único ensaio que usa essa imagem, exige as migrações V001 a V006 de `candidato_doc`, que são internas. O `ensaio-1m-vetor.sh` roda só com o pacote, mas foi escrito para outra imagem (`pgvector/pgvector:0.8.7-pg18-trixie`).

| Opção | A favor | Contra |
|---|---|---|
| **A.** `ensaio-1m-vetor.sh`, sem mudança, sobre a imagem de `imagem/` | Só material publicado; exercita a imagem e as sondas; é a base da fase 1 | Não exercita `pg_repack` numa limpeza, cifragem nem partição |
| **B.** `ensaio-computador-comum.sh`, com migrações reconstruídas a partir dos scripts | Exercita o roteiro inteiro | O esquema seria inventado: um verde não provaria que o pacote publicado roda |
| **C.** `ensaio-computador-comum.sh`, com as migrações originais publicadas | O mais fiel | Depende de a responsável revisar e publicar seis arquivos internos |

**Critério:** a pergunta da fase é se o pacote publicado roda fora de onde nasceu; vale a opção que responde só com o que está publicado.

**Recomendação: A**, e a régua foi escrita com ela. O resultado dirá que `ensaio-computador-comum.sh` não roda só com o pacote, porque isso já é parte da resposta. A opção C pode entrar depois sem travar a fase 1.
