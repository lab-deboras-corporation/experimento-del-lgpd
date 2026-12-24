# Fase 1: por que o resto na tabela variou de 1 a 20 de 20?

**A marca basta para produzir um resto como o de 20 de 20. O 1 de 20 continua sem causa.** Em 1 milhão de linhas, gravar a marca no texto antes do esquecimento levou o resto na tabela, depois do VACUUM, de 4 a 8 para 19 ou 20 de 20. O que decide é onde as linhas vivas da página vão parar: uma previsão feita só com a posição e o tamanho das linhas da página, gravada antes do VACUUM, acertou todas as cópias.

Rodada de 24/12/2026 (UTC), [execução 51605517974](https://github.com/lab-deboras-corporation/experimento-del-lgpd/actions/runs/51605517974), commit `db8baae`, sob a [régua](../../publico/regua.md) mesclada antes no [PR 7](https://github.com/lab-deboras-corporation/experimento-del-lgpd/pull/7). As vinte execuções valeram na primeira tentativa, e não houve outra. Todos os dados são sintéticos.

## Sondas com resto na tabela, depois do VACUUM

Contagem do vetor, de 20 sondas. Em todas as leituras, os 5 controles positivos foram achados.

| Semente | A: sem marca | C: sem marca, com `VACUUM ANALYZE` antes | B: com marca | D: com marca e `VACUUM ANALYZE` antes |
|---|---|---|---|---|
| 11 | 6 | 6 | 20 | 20 |
| 12 | 7 | 7 | 19 | 19 |
| 13 | 4 | 4 | 19 | 19 |
| 14 | 8 | 8 | 20 | 20 |
| 15 | 4 | 4 | 20 | 20 |

Antes do esquecimento e depois do `UPDATE`, 20 de 20 na tabela e no índice, nas vinte. Depois do VACUUM, 0 de 20 no índice, nas vinte. **O controle negativo deu 0 de 20 nas 120 leituras.** A marca, que faz parte do texto, também sobrou depois do VACUUM: 20, 19, 19, 19 e 20 de 20, em B e em D.

**C repetiu A, e D repetiu B, cópia por cópia:** mesma página, mesma posição, mesmo destino. São vinte execuções, mas dez resultados distintos, de cinco conjuntos de sondas.

## O veredito, pela tabela da régua

| Pergunta | Leitura | Conta |
|---|---|---|
| **H1, a marca** aumenta o resto | **Confirmada** | aumento de 14, 12, 15, 12 e 16 sondas, nos dois níveis do outro fator; a régua pedia ao menos 5 em todos os pares |
| **H2, a posição** na página decide o que sobra | **Confirmada** | em A e em C, 29 de 29 previstas como "sobra" e 71 de 71 como "apagada"; em B e em D, 182 de 182 e 6 de 6. Nenhum erro a listar |
| **H3, a geração morta**, a hipótese da seção 5.3 | **Descartada** | em B e em D, das 182 cópias que sobraram, 179 são da versão marcada e 3 da anterior a ela; nenhuma indeterminada |
| `VACUUM ANALYZE` antes | Sem efeito detectado | diferença 0 nos dez pares |
| A posição é o caminho da marca | Sim | em 96 das 98 sondas com resto, em B e em D, não há linha viva com vetor depois da versão marcada; a régua pedia 90% |
| O 1 de 20 da segunda série | **Não reproduzido: continua sem causa** | o menor resto sem marca foi 4 |

Em B e em D, a classe "apagada" tem 6 cópias, menos que as 10 da régua: é publicada e fica fora da conta. O teste de H2 é em A e C.

## O que acontece na página

O VACUUM empurra as linhas vivas para o fim da página e só apaga os bytes que elas passam a ocupar.

- **Sem a marca**, a linha esquecida costuma ter linhas vivas gravadas depois dela. Quando a página é compactada, uma delas cobre o vetor em 71 de 100 casos.
- **Com a marca**, a linha é regravada e passa a ser a última com vetor na página. Quando é esquecida, não há linha viva para cobri-la.

Quatro sondas de B e D fogem desse padrão, e a previsão acertou as quatro. Em todas, a versão marcada não coube na página de origem e foi para outra, onde uma linha viva foi gravada depois dela:

- **Sondas 17 da semente 12 e 18 da semente 13:** a linha viva cobriu o vetor. São as duas sem resto.
- **Sonda 6 da semente 14:** a linha viva cobriu a versão marcada, mas a anterior a ela sobrou na página de origem.
- **Sonda 6 da semente 12:** a linha viva foi parar mais perto do fim da página e não alcançou o vetor, que sobrou.

## O que isto muda no artigo

O artigo não foi editado. Cinco pontos da seção 5.3 e da 8:

1. **O efeito da marca tem um mecanismo medido, em 1 milhão de linhas.** A seção 5.3 já o citava como plausível, sem medida: "o VACUUM só sobrescreve os bytes que uma linha viva passa a ocupar". Aqui ele previu as cópias uma a uma.
2. **A hipótese principal acertou o gatilho e errou o caminho, neste desenho.** O roteiro da marca aumenta o resto, mas o que sobra é a versão marcada, e não a geração morta que ela deixou.
3. **O 4 de 20 da base recriada, sem marca, é compatível** com os 4 a 8 daqui. A comparação foi feita depois de ver os dois números.
4. **O 1 de 20 não.** Pela conta feita antes da rodada, 1 ou menos sai em cerca de 1% das tabelas sem marca. Alguma coisa da segunda série, que esta fase não reproduz, pode ter reduzido o resto; ou foi acaso.
5. **O 2 por 2 da seção 8 foi feito e não fechou a dúvida inteira.** O artigo dizia que fecharia. Ele achou uma causa suficiente para o resto alto, mas não reproduziu o 1 de 20 nem testou o corte de remoção.

**A marca é um `UPDATE` como outro qualquer.** Pelo mecanismo, qualquer linha atualizada pouco antes de ser esquecida tenderia a deixar resto. Isso é previsão: a fase testou uma só atualização, a da marca.

## Limites

- **Bastar não é ser a única causa.** Em 5 milhões, o corte de remoção também mudou entre as séries, e isso não foi testado. Nada foi medido lá nesta fase.
- **O `VACUUM ANALYZE` quase não tinha como agir.** A tabela era recém-carregada, sem versões mortas. "Sem efeito" não vale para uma tabela com histórico.
- **A tabela imita a do artigo, não é ela.** Tem 3,5 linhas por página e `fillfactor` 80, sem as outras colunas e sem o histórico de atualizações da base original, que não está no pacote e pode mudar o desenho das páginas. O `fillfactor` da tabela da terceira série não foi registrado; aqui ele foi fixado em 80.
- **O que pode não valer em 5 milhões:** a regra trata de cada página e não deveria depender da escala. Pode depender dela para onde vai a versão marcada quando não cabe na própria página, o que aqui ocorreu em 14 das 100 sondas.
- **A hipótese não nasceu às cegas.** Ela saiu dos dados da fase 0, e a régua declara isso. O teste usou sementes, tabela e preparação novas.
- **O que foi visto antes da rodada:** o executor foi testado com as sementes 90 a 95, com até 10 mil linhas. Nesses testes, a previsão também acertou todas as cópias; as células sem marca deram 5 de 20, e as com marca, 20 de 20. Ou seja, o efeito já tinha sido visto em escala menor. Os registros desses testes não foram publicados. Dois testes pararam: um por defeito, já corrigido (banco criado sem UTF-8), e um de propósito, para testar a interrupção.
- **Revisão por agentes de IA.** O executor e este texto foram revistos por agentes, e não por pessoas.

## Registro

Iguais nas vinte execuções:

- **Pedido pela issue 1:** `fillfactor` 80; `vacuum (verbose, index_cleanup on) doc`; corte de remoção 0 transações atrás, com 0 versões "mortas mas ainda não removíveis"; nenhum slot de replicação e nenhuma outra transação aberta.
- **Versões:** Postgres 18.7, `vector` 0.8.7, `pg_repack` 1.5.3, `pageinspect` 1.13; Python 3.12.3 e numpy 2.5.5.
- **Parâmetros:** `wal_compression=pglz`, `full_page_writes=on`, `wal_level=logical`, `max_wal_size=4GB`, `min_wal_size=2GB`, `checkpoint_timeout=30min`, `shared_buffers=128MB`, `maintenance_work_mem=2GB`, `max_parallel_maintenance_workers=2`; autovacuum desligado na tabela.
- **Tamanhos:** tabela de 2,16 GiB e índice de 1,53 GiB; área TOAST vazia nos três momentos.
- **Runner:** `ubuntu-24.04`, imagem 20261129.29.1, 4 CPUs, 15,3 ou 15,6 GiB de memória. O uso máximo de disco foi 8,7 GiB, e a menor memória disponível, 11,9 GiB.

Tempos, em segundos. O total não inclui a montagem da imagem.

| Execução | CPU | Carga | Índice | VACUUM | Total |
|---|---|---|---|---|---|
| A11 | AMD EPYC 7763 | 265 | 1.797 | 6.184 | 8.427 |
| B11 | AMD EPYC 9V45 | 140 | 1.682 | 5.388 | 7.353 |
| C11 | Intel(R) Xeon(R) 6973P-C | 157 | 1.736 | 4.988 | 7.083 |
| D11 | AMD EPYC 9V45 | 158 | 1.759 | 5.637 | 7.736 |
| A12 | INTEL(R) XEON(R) PLATINUM 8573C | 192 | 1.600 | 5.622 | 7.574 |
| B12 | AMD EPYC 9V45 | 136 | 1.529 | 4.630 | 6.424 |
| C12 | AMD EPYC 7763 | 263 | 1.681 | 6.025 | 8.158 |
| D12 | Intel(R) Xeon(R) 6975P-C | 164 | 1.781 | 5.372 | 7.639 |
| A13 | AMD EPYC 9V74 | 182 | 1.595 | 6.016 | 7.956 |
| B13 | AMD EPYC 7763 | 263 | 1.714 | 6.413 | 8.608 |
| C13 | AMD EPYC 9V74 | 182 | 1.685 | 6.580 | 8.645 |
| D13 | Intel(R) Xeon(R) 6975P-C | 162 | 1.749 | 5.141 | 7.393 |
| A14 | AMD EPYC 9V74 | 182 | 1.776 | 6.828 | 8.928 |
| B14 | AMD EPYC 9V74 | 187 | 1.676 | 6.704 | 8.726 |
| C14 | AMD EPYC 9V74 | 183 | 1.654 | 6.303 | 8.308 |
| D14 | INTEL(R) XEON(R) PLATINUM 8573C | 230 | 2.039 | 7.024 | 9.585 |
| A15 | Intel(R) Xeon(R) 6975P-C | 166 | 1.828 | 5.365 | 7.564 |
| B15 | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz | 245 | 1.839 | 6.400 | 8.728 |
| C15 | INTEL(R) XEON(R) PLATINUM 8573C | 235 | 1.869 | 6.607 | 8.984 |
| D15 | AMD EPYC 9V45 | 133 | 1.619 | 4.524 | 6.448 |

## Dados e como conferir

Em `dados/execucao-51605517974/`, uma pasta por execução, como saiu do Actions; o nome da pasta perdeu só o sufixo `-tentativa-1`. O `artefatos.tsv` traz o resumo original de cada artefato, conferido na cópia. O `veredito.json` é a saída do `veredito.py`, enviado ao repositório antes da rodada e sem mudança desde então.

```bash
(cd sonda/fase-1/dados && sha256sum -c --quiet SHA256SUMS)
python3 sonda/fase-1/veredito.py sonda/fase-1/dados/execucao-51605517974
python3 sonda/fase-1/conferir.py CÓPIA_DE_UMA_PASTA   # grava conferencia.json, por isso use uma cópia
```

| Arquivo em `sonda/fase-1/` | Papel |
|---|---|
| `previsao-fase-0.py`, `previsao-celulas.py` | a conta que gerou a hipótese e a que registrou a expectativa |
| `gerar.py`, `rodar.py` | os dados sintéticos e uma execução inteira |
| `paginas.py` | a regra de H2: onde está cada cópia e o que se prevê para ela |
| `conferir.py`, `veredito.py` | os critérios de validade e a tabela de decisão da régua |
| `testar.py` | testes da conferência, da regra e do veredito |
| `rodada.json` | o plano que dispara o workflow |
