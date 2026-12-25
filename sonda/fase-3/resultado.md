# Fase 3: a réplica guarda o que o primário já limpou?

**Em dia, não: nas quinze execuções, nenhuma sonda apareceu na tabela ou no índice da réplica sem aparecer também no primário. Atrasada, sim: guardou as 20 de 20, com a limpeza do primário já terminada.** Depois do `VACUUM`, o resto na tabela da réplica depende de um detalhe que ninguém agenda pensando em esquecimento: sem checkpoint durante a limpeza, ela fica com o mesmo resto do primário; com um checkpoint no meio, a tabela dela zera, e a do primário não. Em todos os casos, o `pg_wal` da réplica continuou com as 20 sondas até o fim da medida.

Rodada de 25/12/2026 (UTC), sob a [régua](../../publico/regua.md) mesclada antes no [PR 14](https://github.com/lab-deboras-corporation/experimento-del-lgpd/pull/14). São 100 mil linhas por execução, todas sintéticas, um primário e uma réplica física por streaming. As quinze execuções valeram. Houve **duas tentativas a mais, que pararam por defeito do executor** e foram repetidas com a mesma semente; estão contadas em [Tentativas](#tentativas).

## O que sobrou na tabela

Sondas com resto na tabela, de 20: **primário / réplica**. S é `VACUUM` sem checkpoint durante a limpeza, C é `VACUUM` com um checkpoint no meio, F é `VACUUM FULL`. O número é a semente. Na leitura 1, antes do pedido, todas deram 20 / 20.

| Semente | Célula | Leitura 2, réplica atrasada | Leitura 3, em dia | Leitura 4, depois do tráfego |
|---|---|---|---|---|
| 31 | S | 5 / 20 | 5 / 5 | 0 / 0 |
| 32 | S | 11 / 20 | 11 / 11 | 2 / 2 |
| 33 | S | 3 / 20 | 3 / 3 | 0 / 0 |
| 34 | S | 6 / 20 | 6 / 6 | 0 / 0 |
| 35 | S | 6 / 20 | 6 / 6 | 0 / 0 |
| 31 | C | 5 / 20 | 5 / 0 | 0 / 0 |
| 32 | C | 11 / 20 | 11 / 0 | 2 / 0 |
| 33 | C | 3 / 20 | 3 / 0 | 0 / 0 |
| 34 | C | 6 / 20 | 6 / 0 | 0 / 0 |
| 35 | C | 6 / 20 | 6 / 0 | 0 / 0 |
| 31 | F | 0 / 20 | 0 / 0 | 0 / 0 |
| 32 | F | 0 / 20 | 0 / 0 | 0 / 0 |
| 33 | F | 0 / 20 | 0 / 0 | 0 / 0 |
| 34 | F | 0 / 20 | 0 / 0 | 0 / 0 |
| 35 | F | 0 / 20 | 0 / 0 | 0 / 0 |

No índice, nas quinze: 20 / 20 na leitura 1, 0 / 20 na 2, 0 / 0 na 3 e na 4.

## O veredito, pela tabela da régua

| Pergunta | Leitura | Conta |
|---|---|---|
| **H1, réplica em dia não guarda a mais** | **Confirmada** | em 15 de 15, nas leituras 3 e 4, nenhuma sonda só na réplica |
| **H2, sem checkpoint, sobra o mesmo** | **Confirmada** | em 5 de 5, as mesmas sondas dos dois lados (de 3 a 11), nas mesmas posições do arquivo |
| **H3, com checkpoint no meio, a réplica fica mais limpa** | **Confirmada** | em 5 de 5, 0 na réplica e de 3 a 11 no primário |
| **H4, réplica atrasada guarda tudo** | **Confirmada** | em 15 de 15, 20 de 20 na tabela e no índice da réplica; no primário, 0 no índice e, em F, 0 na tabela |

- **As quatro eram esperadas.** A régua as tirou da leitura do código do Postgres e dizia que H1 quase não tinha como falhar.
- **São cinco conjuntos de sondas em três condições, e não quinze amostras.** As três células da mesma semente têm os mesmos dados. Por isso S e C têm a mesma contagem no primário.
- **H1 só tem o que comparar onde o primário ainda tinha resto:** 10 das 15 execuções na leitura 3 (as de S e C) e 2 na leitura 4 (S32 e C32). Nas outras, os dois lados estavam zerados.

## Por que o checkpoint muda a réplica

A primeira vez que uma página muda depois de um checkpoint, ela vai inteira para o WAL, menos o espaço livre. A réplica restaura essa página com zeros no espaço livre, que é onde fica o resto. O primário não faz isso com a própria página.

Páginas da tabela podadas pela limpeza, e quando a imagem delas foi para o WAL:

| Célula | Páginas podadas, por semente | Imagem antes da poda | Na segunda passada |
|---|---|---|---|
| S | 988, 978, 989, 988, 987 | todas | nenhuma |
| C | 988, 978, 989, 988, 987 | todas | todas |

Em S, a única imagem saiu antes da poda, ainda com a linha dentro, e a réplica refez a limpeza na própria cópia: ficou com o mesmo resto. Em C, o checkpoint fez sair outra imagem na segunda passada, já com o dado no espaço livre: a réplica zerou. Nenhuma página teve imagem na própria poda nem ficou sem imagem. O `VACUUM FULL` não poda páginas; grava arquivos novos.

## O que apareceu sem hipótese

Nada disto decide H1 a H4. São medidas que a régua mandava publicar.

1. **O `pg_wal` da réplica guarda o dado, mesmo com a tabela dela zerada.** 20 de 20 nas leituras 2, 3 e 4, nas quinze. Na leitura 1 era 0, porque a réplica nasceu depois da carga. É o WAL do próprio pedido que leva o dado até lá e, com o `VACUUM` simples, também o da limpeza, pelo vetor, como mediu a fase 2. Aqui os dois trechos não foram lidos em separado. No primário, 20 de 20 nas quatro leituras; em C, na última, só pelo vetor: os segmentos com o texto, reciclados já no checkpoint do meio, provavelmente foram sobrescritos entre as leituras 3 e 4. **Reciclar não apaga:** até a leitura 3, cada réplica já tinha reciclado de 18 a 20 segmentos, inclusive os do pedido, e o dado continuou lá. O segmento reciclado guarda o conteúdo antigo até ser sobrescrito. A medida não foi até esse ponto na réplica, então não dá um prazo.
2. **O tráfego tirou o mesmo dos dois lados, e a régua esperava outra coisa.** Ela previa, na leitura 4, a réplica com menos resto que o primário também em S. Não aconteceu: os dois lados ficaram iguais nas cinco (0, 2, 0, 0 e 0). De 31 sondas com resto na leitura 3, o tráfego de 10% das linhas tirou 29 de cada lado. Pela régua, é a previsão que estava errada. Uma explicação possível, não conferida página por página: o tráfego não tocou nenhuma página de sonda sem cobrir o resto.
3. **A réplica alcançou o primário em 0,5 a 1,5 s** depois de retomada, com cerca de 300 MiB de WAL já recebidos. É o tempo de aplicar, numa máquina sem outra carga. O atraso de uma réplica real não foi medido.
4. **A limpeza gravou cerca de 300 MiB de WAL nos três casos:** 303 a 304 MiB e 47,3 a 47,4 mil imagens de página em S; 308 a 315 MiB e 48,5 a 49,5 mil imagens de página em C; 293 MiB e 48,4 a 48,5 mil imagens de página em F.
5. **Nenhuma sonda apareceu nos outros arquivos do diretório de dados,** dos dois lados e nas quatro leituras. Mas, como na fase 2, o `ANALYZE` guardou nas estatísticas o texto inteiro de algumas pessoas esquecidas: de 0 a 3 das 1.000 por execução, contadas por SQL no primário logo depois do `ANALYZE`, antes do pedido, e não de novo depois da limpeza. Nenhuma era uma das 20 sondas. A réplica física copia esse arquivo também; nela, isso não foi contado.

## O que isto muda no artigo

O artigo não foi editado. Pontos das seções 4, 6 e 8:

1. **Réplica física deixa de ser "não medida"**, dentro dos limites abaixo.
2. **Na réplica, o prazo do esquecimento soma três tempos:** o atraso, o tempo até ela gravar as páginas em disco e o tempo até o `pg_wal` dela ser sobrescrito. Enquanto ela não aplica a limpeza, o dado inteiro está lá, na tabela e no índice. Nenhum dos três foi medido como seria numa réplica real.
3. **Uma sonda precisa ler os dois lados.** Em C, quem lesse só a réplica veria zero, com até 11 de 20 sondas ainda no primário.
4. **O que o artigo diz do `VACUUM` vale para a réplica:** ele não garante zero nela. O `VACUUM FULL` zerou a tabela e o índice dos dois lados, depois de aplicado.

## Limites

- **Em dia quer dizer aplicado e gravado em disco.** Antes de cada leitura, a rodada forçou um checkpoint dos dois lados. Numa réplica real, a página antiga fica no disco até o próximo, e esse tempo não foi medido.
- **Réplica mais limpa não é método de limpeza.** O zero de C é só da tabela da réplica: o primário guarda o resto, e o `pg_wal` dela, o dado.
- **O checkpoint em C foi posto entre as duas passadas do `VACUUM`,** de propósito. Um checkpoint antes da limpeza não foi medido; pelo código, a réplica ficaria como em S se nada lesse a linha depois do pedido. Se uma consulta ou o `ANALYZE` a ler antes do checkpoint, ela pode ficar como em C.
- **Do pedido à leitura 3, nada além da limpeza leu a tabela por SQL.** Num banco em uso, uma consulta pode podar a página antes e mudar qual registro leva a imagem dela.
- **O que pode não valer em 5 milhões:** lá o `VACUUM` atravessa vários checkpoints. A réplica tenderia a ficar como em C, mas parte das páginas pode cair nos dois casos, com resto só em algumas. Também não se sabe quanto a réplica se atrasa ao aplicar uma limpeza desse tamanho.
- **A pausa imita atraso, e não queda.** Réplica desligada, slot parado e consulta longa com `hot_standby_feedback` ligado ficaram de fora.
- **Uma réplica assíncrona, criada antes do pedido, no mesmo runner.** Uma criada depois do `VACUUM` nasce de um backup físico, que leva o resto, como mediu a fase 2. Cascata, réplica lógica e réplica promovida não foram medidas.
- **As sondas não foram atualizadas antes do pedido.** Na fase 1, esse é o caso com menos resto.
- **Só os arquivos, e não o disco.** Apagar um arquivo não sobrescreve os blocos dele.
- **Revisão por agentes de IA.** O executor e este texto foram revistos por agentes, e não por pessoas.

## Tentativas

| Execução do Actions | Commit | O que valeu | O que parou |
|---|---|---|---|
| [51822855823](https://github.com/lab-deboras-corporation/experimento-del-lgpd/actions/runs/51822855823) | `f2af51b` | C31 e F31 | [S31](https://github.com/lab-deboras-corporation/experimento-del-lgpd/actions/runs/51822855823/job/160213653485), na leitura 2 |
| [51833098250](https://github.com/lab-deboras-corporation/experimento-del-lgpd/actions/runs/51833098250) | `b13a042` | S31 e onze das outras doze | [F34](https://github.com/lab-deboras-corporation/experimento-del-lgpd/actions/runs/51833098250/job/160249662814), na leitura 2 |
| [51838100169](https://github.com/lab-deboras-corporation/experimento-del-lgpd/actions/runs/51838100169) | `a3b0c9b` | F34 | — |

As duas paradas foram defeito do executor, e a régua manda repetir com a mesma semente:

- **S31 travou.** O executor abria dois `docker exec` ao mesmo tempo no mesmo contêiner, e em certos tamanhos de saída o Docker trava. A proteção de tempo também não encerrava a etapa. A execução foi cancelada depois de travada, para preservar o log. Agora cada comando só abre depois de o anterior acabar.
- **F34 parou com erro.** O `pg_waldump`, sem o nome dos segmentos, mede o tamanho deles pelo primeiro arquivo que encontra na pasta. Ali, era um segmento futuro, ainda vazio. Agora ele recebe o primeiro e o último segmento do trecho.

Nos dois casos a decisão de repetir saiu do erro, e não da contagem de resto. As tentativas acharam as mesmas sondas e os mesmos controles que as execuções válidas, nos mesmos pontos (10 leituras em S31 e 14 em F34). Entre os três commits, do que faz a medida só mudaram o `rodar.py`, nesses pontos, e o plano. No terceiro entrou também um workflow temporário, que só lia os dados publicados e já foi removido. O `conferir.py` e o `veredito.py` são os de antes da rodada. As execuções feitas com a versão anterior não foram afetadas: os dois defeitos param a execução, não mudam o que ela lê.

**Testes do executor, que não contam como rodada.** Feitos depois do merge da régua, com as sementes 91, 92 e 94 a 97 e 20 mil linhas. Neles já se via o que a rodada mostrou: S igual dos dois lados, C zerada só na réplica, F zerada nos dois, réplica atrasada com 20 de 20, e os dois lados iguais em S depois do tráfego. Os registros não foram publicados. Dois deles pararam no meio, por um erro na primeira versão da correção do `pg_waldump`, refeita antes da F34.

## Validade e registro

O controle negativo deu 0 de 20 nas 480 leituras das quinze execuções, e os controles positivos, 5 de 5 em todas. Os dados foram conferidos de novo fora do runner, com o mesmo `conferir.py`, e deram o mesmo resultado; um recálculo à parte, só com as posições das cópias, chegou às mesmas quatro contas.

Iguais nas quinze execuções, dos dois lados:

- **Versões:** Postgres 18.7, `vector` 0.8.7, `pg_repack` 1.5.3, `pageinspect` 1.13; Python 3.12.3 e numpy 2.5.5.
- **Parâmetros:** os da fase 1 (`fillfactor` 80, `wal_compression=pglz`, `full_page_writes=on`, `wal_level=logical`, `max_wal_size=4GB`, `min_wal_size=2GB`, `checkpoint_timeout=30min`, `maintenance_work_mem=2GB`, autovacuum desligado na tabela), mais `data_checksums=on`, `hot_standby_feedback=off`, sem slot e sem arquivamento.
- **Tamanhos:** tabela de cerca de 221 MiB e índice de cerca de 156 MiB; `pg_wal` com 20 ou 21 segmentos (320 a 336 MiB), menos na réplica da leitura 1, com 2 (32 MiB). O leitor passa também pelas imagens de página descomprimidas, que não entram nessa conta.
- **Runner:** `ubuntu-24.04`, imagem 20261129.29.1, 4 CPUs, 15,3 ou 15,6 GiB de memória. O uso máximo de disco foi 2,1 GiB.

Tempos, em segundos. O total não inclui a montagem da imagem.

| Execução | CPU | Índice | Limpeza | Réplica alcança o primário | Total |
|---|---|---|---|---|---|
| S31 | INTEL(R) XEON(R) PLATINUM 8573C | 82 | 215 | 0,6 | 478 |
| S32 | AMD EPYC 9V74 80-Core | 111 | 250 | 1,5 | 521 |
| S33 | AMD EPYC 9V74 80-Core | 114 | 249 | 0,8 | 525 |
| S34 | Intel(R) Xeon(R) 6975P-C | 90 | 220 | 0,5 | 507 |
| S35 | INTEL(R) XEON(R) PLATINUM 8573C | 124 | 301 | 0,8 | 653 |
| C31 | Intel(R) Xeon(R) Platinum 8370C CPU | 171 | 340 | 0,8 | 756 |
| C32 | INTEL(R) XEON(R) PLATINUM 8573C | 83 | 211 | 0,6 | 469 |
| C33 | AMD EPYC 9V45 96-Core | 124 | 240 | 0,7 | 497 |
| C34 | AMD EPYC 9V74 80-Core | 112 | 249 | 0,8 | 528 |
| C35 | Intel(R) Xeon(R) Platinum 8370C CPU | 125 | 247 | 0,7 | 576 |
| F31 | AMD EPYC 7763 64-Core | 124 | 125 | 0,7 | 440 |
| F32 | AMD EPYC 9V45 96-Core | 92 | 92 | 0,6 | 306 |
| F33 | AMD EPYC 9V74 80-Core | 118 | 122 | 0,7 | 409 |
| F34 | AMD EPYC 9V74 80-Core | 127 | 126 | 0,7 | 422 |
| F35 | AMD EPYC 7763 64-Core | 121 | 121 | 0,7 | 420 |

## Dados e como conferir

Em `dados/execucao-ID/`, uma pasta por execução, como saiu do Actions; o nome perdeu só o sufixo `-tentativa-1`. As pastas das tentativas que pararam são `execucao-51822855823/S31` e `execucao-51833098250/F34`. O `artefatos.tsv` traz o resumo original de cada artefato, conferido na cópia, e o `veredito.json` é a saída do `veredito.py` sobre as quinze que valem.

```bash
(cd sonda/fase-3/dados && sha256sum -c --quiet SHA256SUMS)
mkdir /tmp/quinze && cp -r sonda/fase-3/dados/execucao-51822855823/[CF]31 sonda/fase-3/dados/execucao-51833098250/{S3?,C3?,F3[235]} sonda/fase-3/dados/execucao-51838100169/F34 /tmp/quinze/
python3 sonda/fase-3/veredito.py /tmp/quinze
python3 sonda/fase-3/conferir.py /tmp/quinze/S31      # refaz a conferência e grava conferencia.json na cópia
```

| Arquivo em `sonda/fase-3/` | Papel |
|---|---|
| `rodar.py` | uma execução inteira; os dados, a carga e o leitor vêm das fases 1 e 2 |
| `conferir.py`, `veredito.py` | os critérios de validade e a tabela de decisão da régua |
| `testar.py` | testes da conferência e do veredito, sobre três execuções de teste |
| `rodada.json` | o plano que dispara o workflow |
