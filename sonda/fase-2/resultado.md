# Fase 2: com WAL arquivado e backup, por quanto tempo a assinatura fica?

**A política de backup semanal, anunciada como 7, levou de 9 a 13 ciclos para largar o dado; a diária, também anunciada como 7, levou 6.** Na semanal, o número depende do dia do pedido: quanto mais perto do backup seguinte, menor o prazo. Isso com o `VACUUM FULL`. Com o `VACUUM`, nenhum repositório de backup zerou até o fim da medida, porque cada backup novo levou junto o resto da tabela. O tempo é contado em ciclos: cada um faz o papel de um dia.

Rodada de 25/12/2026 (UTC), [execução 51765916964](https://github.com/lab-deboras-corporation/experimento-del-lgpd/actions/runs/51765916964), commit `71d03f5`, sob a [régua](../../publico/regua.md) mesclada antes no [PR 10](https://github.com/lab-deboras-corporation/experimento-del-lgpd/pull/10). As dez execuções valeram na primeira tentativa, e não houve outra. Nas duas da semente 21, isso depende de como se lê o critério 2 da régua; a responsável decidiu que valem ([issue 11](https://github.com/lab-deboras-corporation/experimento-del-lgpd/issues/11)). São 100 mil linhas por execução, todas sintéticas.

## O prazo medido

Do ciclo do pedido, que aqui é também o da limpeza, ao primeiro ciclo em que o repositório dá 0 de 20 sondas e continua assim até o 16.

| Semente | Pedido no ciclo | `VACUUM FULL`, diária | `VACUUM FULL`, semanal | `VACUUM`, diária | `VACUUM`, semanal |
|---|---|---|---|---|---|
| 21 | 1 | 6 | 13 | mais de 15 | mais de 15 |
| 22 | 2 | 6 | 12 | mais de 14 | mais de 14 |
| 23 | 3 | 6 | 11 | mais de 13 | mais de 13 |
| 24 | 4 | 6 | 10 | mais de 12 | mais de 12 |
| 25 | 5 | 6 | 9 | mais de 11 | mais de 11 |

Até o ciclo anterior ao previsto, todo repositório tinha 20 de 20. A conta com todos os arquivos do backup, e não só tabela, índice e WAL, dá os mesmos prazos.

**Cada dia de pedido foi medido uma vez só.** O que se repetiu cinco vezes foi o acerto da conta, e não o prazo da semanal.

## O veredito, pela tabela da régua

| Pergunta | Leitura | Conta |
|---|---|---|
| **H1, o prazo sai da regra de retenção**, e não do número anunciado | **Confirmada** | nas dez medidas com `VACUUM FULL`, o repositório zerou no ciclo previsto |
| **H2, o backup leva o resto** | **Confirmada** | nas dez medidas com `VACUUM`, no ciclo previsto, a tabela de algum backup feito depois da limpeza tinha de 2 a 9 sondas |
| **H3, o pedido regrava o dado** | **Confirmada** | 20 de 20 no WAL do trecho do esquecimento, nas cinco sementes e nos dois métodos |

As dez medidas de H1 e as dez de H2 vêm de cinco execuções cada, porque as duas políticas leem os mesmos backups. H3 tem cinco resultados, e não dez.

**As três eram esperadas**, e a régua dizia isso antes da rodada. H1 é quase só conta: o que ela testou é se sobrava dado no backup ou no WAL depois do `VACUUM FULL`. Das 20 sondas, não sobrou nenhuma. Outras pessoas esquecidas continuaram nas estatísticas em três das cinco execuções, como se vê adiante.

## Com `VACUUM`, o prazo se renova

Sondas com resto na tabela, de 20, no servidor. Cada backup feito depois da limpeza levou a mesma contagem.

| Semente | Logo depois da limpeza | No backup mais novo do ciclo previsto: diária | Semanal | No ciclo 16 |
|---|---|---|---|---|
| 21 | 5 | 2 | 2 | 1 |
| 22 | 3 | 3 | 3 | 3 |
| 23 | 5 | 4 | 3 | 2 |
| 24 | 9 | 3 | 2 | 1 |
| 25 | 5 | 5 | 3 | 3 |

- Nas dez medidas, o backup **mais novo** do ciclo previsto ainda tinha resto. A contagem do prazo recomeça a cada backup.
- Nas dez, algum backup guardado no ciclo 16 ainda tinha resto: de 2 a 5 sondas.
- O resto caiu ao longo dos ciclos em quatro das cinco sementes; na 22, ficou em 3 do ciclo 2 ao 16. Não zerou em nenhuma. A queda é atribuída ao tráfego, de 0,5% das linhas por ciclo, mas nenhuma execução rodou sem ele para comparar.

## O que apareceu sem hipótese

Nada disto decide H1, H2 ou H3. São medidas que a régua mandava publicar.

1. **O `VACUUM` também regravou os vetores no WAL.** No trecho da limpeza, 20 de 20 sondas pelo vetor e 0 pelo texto, nas cinco sementes. O índice guarda só o vetor, então a origem provável são as páginas dele: o próprio `VACUUM` as grava inteiras no WAL na primeira vez que as muda, antes de zerar o vetor. Isso não foi conferido página por página. Com `VACUUM FULL`, 0 de 20 no mesmo trecho, com os 5 controles achados.
2. **O `pg_wal` do servidor pode durar mais que o repositório.** Aconteceu em uma das cinco execuções com `VACUUM FULL`, e só contra a política diária: em F24, no ciclo 10, o repositório já estava zerado e o `pg_wal` tinha 20 de 20; só zerou no 12. Nas outras quatro, ele zerou antes dos dois repositórios. O segmento reciclado guarda o conteúdo antigo até ser sobrescrito. Todas essas leituras acharam os 5 controles.
3. **As estatísticas guardam pessoas esquecidas.** O `ANALYZE`, feito uma vez só, no ciclo 0, guardou 101 textos inteiros por execução, e entre eles havia de 0 a 3 dos 1.000 esquecidos. São 12 ocorrências nas dez execuções, que podem repetir pessoas, porque os dois métodos esquecem as mesmas. A contagem é por SQL, no servidor. No ciclo 16, todos continuavam lá. Nenhum era uma das 20 sondas, e por isso não aparecem nos prazos acima. O arquivo das estatísticas vai em todo backup: para essas pessoas, nem o `VACUUM FULL` da tabela cumpre o prazo. Refazer o `ANALYZE` troca o texto em uso, mas a versão antiga pode continuar no arquivo até ser sobrescrita, como acontece na tabela. Isso não foi medido.

**Contagem por ciclo, a partir da limpeza.** Sondas achadas, de 20. O primeiro número é o do ciclo da limpeza, o segundo é o de 1 ciclo depois, e assim até o ciclo 16. A tabela de cada backup tem as mesmas sondas da tabela do servidor no mesmo ciclo.

| Execução | Tabela | `pg_wal` do servidor |
|---|---|---|
| V21 | 5, 4 (4 vezes), 3, 2 (9 vezes), 1 | 20 (3 vezes), 16 (6 vezes), 0 até o 16 |
| V22 | 3 (15 vezes) | 20 (4 vezes), 0 até o 16 |
| V23 | 5, 5, 4 (6 vezes), 3 (5 vezes), 2 | 20 (7 vezes), 11, 0 até o 16 |
| V24 | 9, 8, 5, 4, 3 (6 vezes), 2, 2, 1 | 20 (10 vezes), 5, 0 até o 16 |
| V25 | 5 (8 vezes), 3 (4 vezes) | 20 (8 vezes), 17, 17, 0 até o 16 |
| F21 | 0 até o 16 | 20 (5 vezes), 0 até o 16 |
| F22 | 0 até o 16 | 20 (4 vezes), 0 até o 16 |
| F23 | 0 até o 16 | 20, 8, 0 até o 16 |
| F24 | 0 até o 16 | 20 (7 vezes), 6, 0 até o 16 |
| F25 | 0 até o 16 | 20, 20, 5, 0 até o 16 |

O índice deu 0 de 20 em todos os ciclos a partir da limpeza, nos dois métodos. O WAL arquivado deu 20 de 20 no ciclo da limpeza, que é também o do pedido, e 0 de 20 em cada ciclo seguinte. As séries completas estão no `conferencia.json` e no `leituras.jsonl` de cada execução.

## O que isto muda no artigo

O artigo não foi editado. Três pontos das seções 6 e 8:

1. **"O prazo do esquecimento passa a ser o prazo de retenção deles" vale para a tabela, o índice e o WAL do repositório, com duas condições.** A limpeza precisa zerar a tabela e o índice, e "prazo de retenção" precisa ser o tempo até sair o último backup anterior à limpeza, e não o número anunciado. Mesmo assim, o dado pode durar mais em dois lugares: nas estatísticas, que vão em todo backup, e no `pg_wal` do servidor.
2. **Com `VACUUM`, a retenção não basta como prazo.** Os backups feitos depois da limpeza ainda levam o resto.
3. **Backup e WAL arquivado deixam de ser "não medidos"**, dentro dos limites abaixo.

## Limites

- **Ciclo não é dia.** Só vira dia se a política real rodar como a daqui: backup na hora, expurgo logo depois. Atraso no expurgo soma ao prazo.
- **O pedido veio sempre antes do backup do ciclo, e a limpeza, logo depois do pedido.** Só foram medidos pedidos nos ciclos 1 a 5. Pela conta, a faixa completa da semanal vai de 7 a 14, e um pedido feito logo depois do backup daria 7 na diária. Limpeza atrasada adia o começo do prazo, e isso também não foi medido.
- **As duas políticas diferem na frequência e na regra.** A diferença entre elas não é atribuída a uma só.
- **H3 vale para página que não mudou desde o último checkpoint**, caso que a rodada garante. Se a página já tinha mudado, a imagem com o dado foi para o WAL um pouco antes do pedido.
- **As sondas não foram atualizadas antes do pedido.** Na fase 1, esse é o caso com menos resto. Com linha recém-atualizada, os backups tenderiam a levar mais.
- **O que pode não valer em 5 milhões:** lá a limpeza dura muito mais e pode coincidir com um backup, que levaria páginas ainda com o dado. Aqui, nada escreve durante o backup, e ele só começa depois da limpeza. O ritmo com que o tráfego apaga o resto também pode mudar. A regra de retenção não depende da escala.
- **Um só volume de tráfego.** Com mais escrita, o resto tende a sumir antes; com menos, a durar mais.
- **Só o repositório, e não o disco.** Apagar um arquivo não sobrescreve os blocos dele. Ficam fora armazenamento com versões, retrato de disco, backup incremental, e WAL ou backup comprimido ou cifrado.
- **Não se testou restauração.** A assinatura prova que os bytes estão no backup.
- **Arquivos do backup fora da tabela, do índice e das estatísticas** não têm controle positivo, exceção que a régua declara. Neles, nenhuma sonda foi achada, o que não prova ausência.
- **Um caso que a régua não previu, na semente 21.** No ciclo 0, a releitura do repositório achou os 5 controles na tabela e no índice, e nenhum no WAL. Ali o repositório só guarda o WAL escrito durante o primeiro backup, que não os contém. A régua pede 5 de 5 "em toda releitura do repositório" e não trata desse caso. O `conferir.py`, escrito antes da rodada, aceita os controles achados no resto do repositório. Se a régua exigir os controles também no WAL sozinho, V21 e F21 não valem, e H1, H2 e H3 ficam inconclusivas. Nenhum prazo depende dessa leitura. A responsável decidiu, na [issue 11](https://github.com/lab-deboras-corporation/experimento-del-lgpd/issues/11) e depois do resultado, que a releitura é do repositório inteiro e que as dez valem.
- **O que foi visto antes da rodada:** o executor foi testado com as sementes 91 a 95, com 5 ou 20 mil linhas. Com `VACUUM FULL`, os repositórios zeraram no ciclo previsto; com `VACUUM`, não zeraram, e o trecho do esquecimento deu 20 de 20. Os registros desses testes não foram publicados. Um teste foi cortado pelo limite de tempo do comando.
- **Revisão por agentes de IA.** O executor e este texto foram revistos por agentes, e não por pessoas.

## Validade e registro

O controle negativo deu 0 de 20 nas 2.390 leituras. Os 17 backups de cada execução passaram no `pg_verifybackup`, sem falha de arquivamento. A releitura do repositório inteiro, nos quatro momentos da régua, achou as mesmas sondas que a junção das leituras feitas quando cada arquivo nasceu.

Iguais nas dez execuções:

- **Versões:** Postgres 18.7, `vector` 0.8.7, `pg_repack` 1.5.3, `pageinspect` 1.13; Python 3.12.3 e numpy 2.5.5.
- **Parâmetros:** os da fase 1 (`fillfactor` 80, `wal_compression=pglz`, `full_page_writes=on`, `wal_level=logical`, `max_wal_size=4GB`, `min_wal_size=2GB`, `checkpoint_timeout=30min`, autovacuum desligado na tabela), mais `archive_mode=on`.
- **Limpeza:** corte de remoção 0 transações atrás, nenhuma outra transação aberta, 0 versões "mortas mas ainda não removíveis".
- **Tamanhos:** tabela de cerca de 220 MiB e índice de cerca de 155 MiB por backup; de 73 a 74 segmentos de WAL arquivados.
- **Runner:** `ubuntu-24.04`, imagem 20261129.29.1, 4 CPUs, 15,3 ou 15,6 GiB de memória. O uso máximo de disco foi 5,2 GiB.

Tempos, em segundos. O total não inclui a montagem da imagem.

| Execução | CPU | Carga | Índice | Limpeza | Total |
|---|---|---|---|---|---|
| V21 | Intel(R) Xeon(R) 6975P-C | 17 | 83 | 213 | 1.151 |
| F21 | AMD EPYC 7763 | 28 | 130 | 133 | 976 |
| V22 | AMD EPYC 7763 | 28 | 130 | 258 | 1.102 |
| F22 | AMD EPYC 9V74 | 19 | 117 | 118 | 856 |
| V23 | Intel(R) Xeon(R) 6975P-C | 18 | 103 | 230 | 1.263 |
| F23 | AMD EPYC 9V74 | 20 | 108 | 108 | 872 |
| V24 | Intel(R) Xeon(R) 6975P-C | 18 | 106 | 234 | 1.378 |
| F24 | AMD EPYC 9V74 | 20 | 125 | 115 | 898 |
| V25 | AMD EPYC 7763 | 28 | 121 | 237 | 1.094 |
| F25 | Intel(R) Xeon(R) 6975P-C | 17 | 86 | 87 | 968 |

## Dados e como conferir

Em `dados/execucao-51765916964/`, uma pasta por execução, como saiu do Actions; o nome da pasta perdeu só o sufixo `-tentativa-1`. V é `VACUUM`, F é `VACUUM FULL`, e o número é a semente. O `artefatos.tsv` traz o resumo original de cada artefato, conferido na cópia. O `veredito.json` é a saída do `veredito.py`, enviado ao repositório antes da rodada e sem mudança desde então.

```bash
(cd sonda/fase-2/dados && sha256sum -c --quiet SHA256SUMS)
python3 sonda/fase-2/veredito.py sonda/fase-2/dados/execucao-51765916964
python3 sonda/fase-2/conferir.py CÓPIA_DE_UMA_PASTA   # grava conferencia.json, por isso use uma cópia
```

| Arquivo em `sonda/fase-2/` | Papel |
|---|---|
| `rodar.py` | uma execução inteira; os dados e a carga vêm do `gerar.py` e do `rodar.py` da fase 1 |
| `politicas.py` | as duas políticas de retenção |
| `leitor.py` | quais sondas aparecem em cada arquivo, inclusive no WAL |
| `conferir.py`, `veredito.py` | os critérios de validade e a tabela de decisão da régua |
| `testar.py` | testes do leitor, das políticas, da conferência e do veredito |
| `rodada.json` | o plano que dispara o workflow |
