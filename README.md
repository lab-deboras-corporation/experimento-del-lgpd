# Esquecer de verdade num sistema com eventos: onde o dado de uma pessoa fica depois do DELETE

**Versão de 21/12/2026. A responsável pelo laboratório revisou este texto e aprovou a publicação em 21/12/2026.**

> **Antes de ler.** Todos os dados deste texto são **sintéticos**: perfis de candidatos gerados por programa, com texto e vetores únicos, sem nenhuma pessoa real. **Não há juiz de modelo de linguagem** em nenhuma medida: o que decide se o dado sumiu é um programa que procura bytes nos arquivos; nas séries de 5 milhões, ele é conferido por controles positivos. Os números vêm de rodadas já feitas; nada foi rodado para escrever este texto. A conferência dos fatos foi feita por **dois agentes de inteligência artificial (IA), e não por pessoas**: um subagente com papel de administrador de banco de dados e um revisor adversário, também subagente, que não tinha visto o trabalho. Além da responsável pelo laboratório, que aprovou a publicação, nenhuma pessoa revisou o texto, e não houve replicação independente. Os dados e os scripts estão abertos, para quem quiser contestar (seção 9).

## 1. Resumo

Quando uma pessoa pede para ser esquecida, o caminho comum é apagar ou anular a linha e conferir que nenhuma interface de programação (API) a devolve mais. Num sistema com eventos isso não basta, porque o dado é copiado por construção: tabela de origem, tabela de saída de eventos (outbox), tópico Kafka, índice de busca, tabela com vetor, páginas do banco, registro de escrita antecipada do Postgres (WAL, do inglês *write-ahead log*) e backup.

Medimos onde o dado continua, num laboratório com dado sintético, em três séries:

1. **Caminho lógico e cópias derivadas**, num ambiente de desenvolvimento com os serviços completos e cerca de 100 mil perfis: o dado sumiu de todas as API em 8,2 s (percentil 95, p95) sem carga e 9,2 s com carga, e nenhum dos 40 perfis marcados voltou depois de um evento de criação atrasado e de uma recarga em massa (a fila de falhas estava vazia, então essa via não foi testada de fato). O índice de busca e o tópico Kafka ficaram sem a marca em horas, numa série sem controles positivos. O Postgres de origem, não: 40 de 40 marcas seguiam nos arquivos cinco horas depois.
2. **Resíduo físico no Postgres**, numa base de 5 milhões de perfis com 1% esquecido: o `UPDATE` que anula o perfil não tira nada dos arquivos; o VACUUM limpa o índice vetorial e deixa resto na tabela e no WAL; o VACUUM FULL zerou tabela, índice e WAL nos arquivos lidos, numa configuração sem arquivamento de WAL.
3. **Métodos de limpeza** na mesma escala, com a régua fixada antes: a reescrita da tabela (`pg_repack`) zerou tabela e índice e levou quase o mesmo tempo para 500 ou 50 mil pessoas (34 e 38 minutos), com o mesmo WAL total; o VACUUM custa pelo volume esquecido (71 s a 46 min), mas deixa resto na tabela; apagar a chave de cifragem de cada pessoa tornou o texto ilegível, mas não passou pela régua, porque a chave apagada continuou no WAL e o custo de escrita e de leitura passou do limite; o vetor de busca, que não é cifrado, continuou em claro.

O limite principal: uma execução por célula, 20 sondas por momento, poucas máquinas (uma ou duas por série), e nenhuma medida de backup, WAL arquivado, réplica ou logs. O resto na tabela depois do VACUUM variou de 1 de 20 a 20 de 20 entre duas rodadas, sem causa confirmada; por isso o texto afirma só que o VACUUM **não garante** zero, e não uma taxa.

## 2. O problema e o modelo de ameaça

Leis de proteção de dados dão à pessoa o direito de pedir a eliminação dos seus dados, como o artigo 18 da Lei Geral de Proteção de Dados Pessoais brasileira ([LGPD, Lei 13.709/2018](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm)) e o artigo 17 do Regulamento Geral sobre a Proteção de Dados europeu ([GDPR](https://gdpr-info.eu/art-17-gdpr/)). Este texto não discute o que a lei exige. Discute uma pergunta de engenharia anterior: **depois do pedido, onde os bytes ainda estão, e por quanto tempo?**

Em sistemas com eventos, a resposta tem muitos relógios. A compactação do Kafka só roda em segmento fechado, e o segmento só fecha com escrita nova. O VACUUM do Postgres marca espaço para reuso, mas só sobrescreve a página quando chega dado novo. O WAL fica até os segmentos serem reciclados, e com arquivamento ligado fica pelo prazo de retenção do arquivo. Alguns relógios só andam com tráfego.

**Modelo de ameaça.** "Resto", aqui, quer dizer que a assinatura em bytes do dado está num arquivo que o banco ainda guarda: arquivo da tabela, do índice ou do diretório do WAL. Quem tem esses arquivos é quem opera o servidor, quem tira uma cópia do disco, ou um backup feito depois do pedido. Não afirmamos que alguém extraiu um perfil completo; afirmamos que os bytes estavam lá. A literatura de forense de banco de dados mostra que registros apagados se recuperam de páginas e logs (seção 7).

## 3. Método

**Perfis marcados.** Cada perfil sondado recebe um texto sintético único e um vetor próprio, para que a sonda procure exatamente aqueles bytes.

**Uma sonda por lugar.** Para as API: chamadas de leitura, busca em três modos e as tabelas de apoio, a cada poucos segundos, até a última deixar de devolver o perfil. Para o índice de busca e o Kafka: leitura dos segmentos e do tópico a cada 15 minutos, 25 rodadas. Para o Postgres: leitura bruta dos arquivos da tabela (incluindo a área de valores grandes, TOAST), do índice vetorial (HNSW, do inglês *hierarchical navigable small world*) e do diretório do WAL, à procura dos 64 bytes do vetor e, na terceira série, do texto. Antes de cada leitura roda um `CHECKPOINT`, para que as páginas em memória estejam no arquivo.

**Controles positivos (só nas séries de 5 milhões).** Em cada momento, a sonda procura também 5 perfis que não foram esquecidos. Se não acha os controles na tabela ou no índice, a leitura não vale e a rodada para. É o que protege contra o erro mais perigoso deste tipo de estudo: um zero que vem de sonda cega. No WAL a sensibilidade é parcial: a sonda achou 4 de 5 controles na maior parte dos momentos e 1 de 5 logo depois do VACUUM, e as contagens do WAL devem ser lidas com isso. Onde os controles falharam por inteiro (o texto no WAL, por causa da compressão), a linha foi marcada "sem conclusão", e não "zero". A série de desenvolvimento não tem controles positivos: os seus zeros dizem que a sonda não achou a marca, sem prova independente de que a acharia.

**Ressurreição.** Depois do esquecimento, o roteiro publica um evento de criação atrasado para cada perfil, reprocessa a fila de falhas e roda a recarga em massa. Confere se o último registro da chave no tópico continua sendo o de remoção. A fila de falhas estava vazia na medição, então só duas das três vias foram de fato exercidas.

**Dados dos outros.** Antes e depois de cada fase, contagens e um resumo criptográfico (md5) de 1.000 perfis fora do experimento, para provar que a limpeza não tocou quem não pediu.

**Régua escrita antes.** O método da primeira série foi escrito antes da ferramenta, com metas de projeto por lugar (60 s para as API sem carga, 300 s com carga, 3 h para o Kafka, 24 h para o índice de busca, 1 h para o Postgres). A meta de 1 h do Postgres de origem foi trocada por 24 h **depois** que ele a reprovou, junto com a decisão de um VACUUM FULL noturno; o resultado aqui é contado pela meta original. A régua da terceira série (resto zero, até 60 minutos do pedido ao último resto, trava de escrita até 60 s, WAL por pessoa, custo da cifragem) foi fixada antes da primeira máquina e não mudou. Não houve um protocolo único: as três séries foram congeladas em momentos diferentes e são reunidas neste texto. A segunda série é descritiva; a primeira e a terceira têm metas que podiam passar ou não passar, e os dois desfechos aconteceram.

**Configuração do Postgres** nas séries de escala: Postgres 18.7, pgvector 0.8.7, `wal_compression=pglz`, `full_page_writes=on`, `max_wal_size` de 4 GB, sem arquivamento de WAL, sem réplica e sem backup. A tabela tinha `fillfactor` 80 (fração da página que a carga enche) na segunda série; na terceira, esse parâmetro da tabela única não foi registrado. Máquinas virtuais alugadas, de uso único, destruídas ao fim de cada série: uma na segunda série; duas na terceira, com as células de tabela única numa e as particionadas na outra.

## 4. O sistema e os lugares

O caminho de um perfil, do serviço de origem até as cópias:

```
                         escrita na mesma transação
  serviço de origem ──► [tabela do perfil] + [outbox]
                                               │  captura de mudanças (Debezium)
                                               ▼
                                  [tópico Kafka compactado] ──► [fila de falhas]
                                               │
                                               ▼
                         serviço indexador ──► [índice de busca (OpenSearch)]
                                           └─► [tabela com vetor (Postgres + pgvector)]

  Em cada Postgres: páginas da tabela, índice vetorial, WAL  ──►  (backup, WAL arquivado, réplica)
  Em todo serviço: logs, métricas, traços
```

| Lugar | Medido? | Série |
|---|---|---|
| API (leitura, busca, tabelas de apoio, serviço de identidade) | sim, tempo até sumir | desenvolvimento |
| Índice de busca, segmentos e log de transação | sim | desenvolvimento |
| Tópico Kafka compactado (registro de remoção como último da chave) | sim | desenvolvimento |
| Páginas da tabela e área TOAST | sim, bytes | desenvolvimento e 5 milhões |
| Índice vetorial HNSW | sim, bytes | desenvolvimento e 5 milhões |
| WAL local, sem arquivamento | sim, bytes | desenvolvimento e 5 milhões |
| Tombstone do Kafka (registro de valor nulo que apaga a chave) | **não**: o prazo real não foi medido | — |
| Fila de falhas | **não**: nenhum evento caiu nela durante a medição | — |
| Backup, WAL arquivado, réplica | **não** | — |
| Logs, métricas, traços | **não**: há só uma meta declarada | — |
| Cópia num provedor de modelo de linguagem | **não** | — |

## 5. Resultados

### 5.1 O caminho lógico some em segundos; o Postgres de origem, não

Ambiente de desenvolvimento, cerca de 100 mil perfis, 40 marcados (20 sem carga, 20 com 29 buscas e 5 atualizações por segundo durante 300 s, sem erro). Uma execução.

| Medida | Resultado |
|---|---|
| Do 204 do `DELETE` até nenhuma API devolver o perfil, sem carga | p95 8,2 s (mediana 8,1 s; máximo 21,1 s, num perfil) |
| Idem, com carga | p95 9,2 s (mediana 4,6 s) |
| Perfis que voltaram (evento atrasado e recarga; a fila de falhas estava vazia) | 0 de 40 |

O último lugar a limpar foi sempre o serviço de identidade, que processa remoções a cada 10 s; os demais ficaram abaixo de 2 s. O tempo das API é, portanto, sobretudo um parâmetro de configuração desse ciclo, e não uma propriedade da arquitetura; a mediana menor com carga provavelmente reflete em que ponto do ciclo cada remoção caiu (não conferido). Com 20 perfis por grupo, o p95 é praticamente o segundo maior valor.

As cópias derivadas, na mesma execução (p95 do tempo até a marca sumir):

| Lugar | Tempo | Marcas que restaram |
|---|---|---|
| Índice de busca, segmentos | 5,2 h (na fusão de segmentos agendada) | 0 de 40 |
| Índice de busca, log de transação | 26 min | 0 de 40 |
| Tópico Kafka compactado | 26 min | 0 de 40 |
| Postgres do serviço de busca (tabela, índices, HNSW) | 56 min, nos 22 que saíram | 17 de 40, e 1 que a sonda nunca viu |
| Postgres do serviço de origem | não saiu | 40 de 40, cinco horas depois e após 5 VACUUM simples |
| WAL do Postgres | — | 40 de 40 |

A leitura mais plausível da diferença entre os dois bancos é o tráfego de escrita, mas é uma associação, não uma causa provada: são dois bancos, com esquemas e índices diferentes, numa execução. O VACUUM simples marca o espaço para reuso e não escreve zeros; a marca só some quando uma escrita nova cai na mesma página. No banco da busca há escrita, e 22 marcas saíram (o tempo de 56 min vale só para elas). No banco de origem quase não há, e nenhuma saiu em cinco horas. Os zeros desta tabela vêm de sondas sem controle positivo, e uma marca nunca foi vista pela sonda do banco da busca, o que é sinal de que ela pode falhar. A resposta adotada no projeto foi um VACUUM FULL noturno nas tabelas de origem, com a meta passando a 24 h; não houve medição do resto depois disso.

### 5.2 Em 5 milhões: anular não apaga, e o VACUUM apaga só o índice

Base de 5 milhões de perfis, 50 mil esquecidos (1%) por um `UPDATE` que anula texto, vetores e vínculos. Sondas com resto, de 20, e controles achados, de 5. Uma execução.

| Momento | Tabela | Índice HNSW | WAL | Controles (tabela, índice, WAL) |
|---|---|---|---|---|
| antes do esquecimento | 20 | 20 | 15 | 5, 5, 4 |
| depois do `UPDATE` que anula | 19 | 20 | 20 | 5, 5, 4 |
| depois do VACUUM (47 min) | 1 | 0 | 7 | 5, 5, 1 |
| depois do VACUUM FULL (32 min) | 0 | 0 | 0 | 5, 5, 4 |

Leituras:

- **Anular não apaga.** O `UPDATE` grava uma versão nova da linha e deixa a antiga na página. O vetor aparece no WAL em 20 de 20, com 35 cópias: o WAL guarda a imagem da página.
- **O VACUUM limpa o índice vetorial, não a tabela.** O pgvector zera o vetor do elemento ao marcá-lo apagado, e o HNSW foi a 0. Na tabela, o VACUUM poda a versão morta, mas os bytes ficam no espaço livre da página.
- **O VACUUM é caro.** Foram 2.817 s, cerca de 27,5 GB de WAL e 3,85 milhões de imagens de página, quase todo o tempo na limpeza dos índices. Para comparar a ordem de grandeza: construir o mesmo índice vetorial do zero, na carga da base, levou 1.577 s (o VACUUM levou 1,8 vez isso; 3,1 vezes num ensaio de 1 milhão). Não é uma alternativa equivalente: reconstruir o índice não limpa a tabela. A documentação do pgvector avisa que o VACUUM de índice HNSW é lento e sugere reindexar antes ([pgvector](https://github.com/pgvector/pgvector)). O VACUUM não devolve espaço: tabela com 11.082 MiB e índice com 7.620 MiB, antes e depois.
- **O zero do VACUUM FULL depende da configuração.** O VACUUM FULL reescreveu tabela e índices e gerou cerca de 14 GB de WAL, que reciclaram os segmentos antigos. Depois dele a sonda achou 4 de 5 controles no WAL: o zero não vem de sonda cega, mas a sensibilidade é parcial. E ele vale **nesta configuração**: sem arquivamento, sem réplica atrasada, sem backup, com `max_wal_size` de 4 GB. Com qualquer um deles, as cópias seguem pelo prazo de retenção. A contagem do WAL mede, sobretudo, quanto WAL se escreveu depois, e não o método de limpeza. O VACUUM FULL bloqueia a tabela durante toda a operação, aqui cerca de 32 minutos.
- **O recall do índice não piorou.** O recall (fração dos vizinhos exatos recuperados) foi de 0,948 (intervalo de 0,917 a 0,974) para 0,965 (0,944 a 0,983) nas consultas pouco seletivas e de 0,978 para 0,998 nas muito seletivas, numa execução. Não afirmamos melhora: os intervalos se cruzam, a referência exata muda quando os esquecidos saem do conjunto, e duas consultas do "antes" voltaram sem candidatos, por causa não investigada.

Uma correção nossa, porque ela ensina: antes desta rodada, tínhamos escrito que o WAL "não dá positivo por construção", porque as imagens de página saem comprimidas. Estava errado, e quem mostrou foi a própria sonda achando o vetor no WAL (20 de 20 depois da anulação). Com `pglz`, o vetor aparece em claro no WAL; a explicação que registramos, não testada, é que o algoritmo não comprime bem dados de alta entropia, como um vetor, e grava a imagem sem compressão.

### 5.3 O resto na tabela variou de 1 a 20 de 20, e não sabemos por quê

A terceira série repetiu o esquecimento e o VACUUM (com limpeza de índice ligada) nas mesmas 20 pessoas (escolhidas pelo resumo `sha256` do id), com o mesmo vetor e o mesmo Postgres, numa base preparada de outro jeito. O resto na tabela foi de **20 de 20**, em 1%, 0,1% e 0,01% esquecidos. Na segunda série tinha sido **1 de 20**. Uma célula com a tabela recriada (a base cifrada, com `fillfactor` 80) deu **4 de 20**. No WAL, 9 de 20 contra 7 de 20.

O que os registros descartam: as duas rodadas leram o mesmo volume de tabela (11,62 GB, ou 11.082 MiB), com a mesma assinatura de 64 bytes; o VACUUM visitou a mesma fração de páginas (33,1%), incluindo as das sondas; e as duas rodaram `CHECKPOINT` antes de ler.

O que os registros **não** descartam:
- *Versões seguradas.* O VACUUM removeu quase o mesmo número de versões mortas (49.783 e 49.777), com 0 e 1 "morta mas ainda não removível". Mas, na terceira série, um processo de medida fazia atualizações a cada 200 ms durante o VACUUM, e o corte de remoção ficou 26.730 transações atrás, contra 0 na segunda. Os registros também não incluem os slots de replicação, então um slot parado não está excluído.
- *Desenho da tabela.* O `fillfactor` da tabela única da terceira série não foi registrado. É ele que decide quanto espaço livre cada página tem para a versão nova de um `UPDATE`.
- *Opções do comando.* A segunda série registrou "VACUUM"; a terceira, "VACUUM com limpeza de índice". Os registros não permitem dizer se as opções eram idênticas.

A hipótese principal, não confirmada: a base da terceira série ganhou uma geração de versões mortas antes de qualquer esquecimento, porque o roteiro gravou uma marca no texto de 25 linhas depois de um `VACUUM ANALYZE`. Os números combinam em parte: antes de esquecer, o mesmo vetor aparece 20 vezes na segunda série e 33 na terceira. Mas o texto novo, que só existe nas versões gravadas depois da marca, também aparece 33 vezes, o que enfraquece essa leitura. O mecanismo plausível, conhecimento do Postgres e não medida nossa, é que o VACUUM só sobrescreve os bytes que uma linha viva passa a ocupar ao ser compactada na página; o resto do espaço guarda o dado antigo até uma escrita nova. O resto dependeria, então, do desenho de cada página. Nenhuma rodada leu páginas.

**O que se afirma:** um VACUUM simples não garante zero na tabela, e a faixa observada vai de 1 a 20 de 20. "1 de 20" não é uma taxa; as três células de "20 de 20" partem da mesma base e das mesmas pessoas e não são amostras independentes. Uma rodada pequena, num computador comum, fecharia a dúvida (seção 8).

### 5.4 Os métodos de limpeza: quem custa pelo volume e quem custa pelo tamanho

Mesma base de 5 milhões, régua fixada antes. Uma execução por célula.

| Método | Resto na tabela, TOAST e índice (de 20) | Resto no WAL inteiro (de 20) | Tempo | Trava máxima de escrita | WAL por pessoa |
|---|---|---|---|---|---|
| `pg_repack`, 1% (50 mil) | 0; controles 5 de 5 | 0 | 37,9 min | 7,96 s | 494 KB |
| `pg_repack`, 0,01% (500) | 0 | 0 | 34,2 min | 7,02 s | 45,2 MB |
| `pg_repack` em 32 partições, 1% | 0 | **3** (causa não investigada) | 31,4 min | 5,4 s por partição | 328 KB |
| VACUUM com limpeza de índice, 1% / 0,1% / 0,01% | 20 na tabela e TOAST; 0 no índice | 9 / 20 / 20 | 46,1 / 7,6 / 1,2 min | até 0,40 s | ~0,6 MB |

O `pg_repack` é uma extensão que reescreve a tabela sem a trava exclusiva longa do VACUUM FULL, com uma trava curta no fim ([pg_repack](https://reorg.github.io/pg_repack/)).

- **Volume contra tamanho.** Entre 1% e 0,01% esquecidos, o tempo do VACUUM caiu 38,9 vezes, e o do `pg_repack`, 1,11 vez (37,9 contra 34,2 min, numa execução cada). O tempo do VACUUM acompanha o que se esquece; o da reescrita acompanha o tamanho da tabela. Os tempos dos dois se cruzariam perto de 0,8% esquecido, por interpolação, sem célula medida ali.
- **O WAL da reescrita.** O `pg_repack` gera 22 a 24 GB de WAL para qualquer volume, então o WAL por pessoa varia 94 vezes (494 KB a 1%, 45,2 MB a 0,01%) e só fica baixo quando se esquece muita gente de uma vez. A meta de 55 KB por pessoa não foi cumprida em nenhuma célula.
- **Partição ajuda pouco.** Com 32 partições, a trava máxima caiu de 8 s para 5 a 7 s e o tempo total, 17%. As partições são por resumo do id, então os esquecidos caem em todas, e o trabalho não diminui, como o desenho previa. A comparação mistura partição e máquina: as células particionadas rodaram numa máquina e as únicas noutra, com a mesma configuração e a mesma base. O WAL inteiro mostrou 3 de 20 nas duas células particionadas, contra 0 nas únicas; os dois clusters tinham históricos de WAL diferentes, e a causa não foi investigada. A reescrita particionada, portanto, zerou tabela e índice, mas não o WAL.

**Cifragem por pessoa.** O texto de cada perfil foi cifrado (AES em modo CBC, vetor de inicialização por linha) com uma chave própria, guardada numa tabela de chaves no mesmo Postgres. Esquecer é apagar a chave.

| Medida | Resultado | Régua |
|---|---|---|
| Perfis decifráveis antes e depois de apagar a chave | 20 para 0 | 0 |
| Chave no arquivo da tabela de chaves, depois do VACUUM FULL dela | 0 de 20 | 0 |
| Chave no WAL gerado durante a ação | 2 de 20 | 0 |
| Chave no WAL inteiro | 7 de 20 | 0 |
| Custo de escrita (amostra de 500 mil linhas) | +30% | até +20% |
| Custo de leitura (p95 da hidratação, lote de 200 perfis, 300 chamadas) | +65% (p95 de 3,3 ms contra 2,0 ms) | até +20% |
| Tamanho da tabela com a área TOAST (a amostra de 500 mil linhas deu +4,8%) | +0,9% | até +15% |

O texto ficou ilegível, mas a chave apagada continuou no WAL, e o item **não passa** pela régua; também não passa pelo custo de escrita e de leitura. A tabela de chaves tinha a limpeza automática desligada, e a chave saiu do arquivo dela com o VACUUM FULL; o que sobrou estava no WAL. O resultado vale para chaves guardadas no mesmo cluster do dado. Não testamos chaves num serviço externo: ele tiraria a chave do WAL do banco, mas não o custo, e provavelmente acrescentaria latência de leitura. O vetor de busca não é cifrado neste desenho e continua em claro: a cifragem, sozinha, não esquece o perfil.

## 6. O que isso quer dizer para quem projeta

- **"Nenhuma API devolve" é uma medida insuficiente para esquecimento.** É a mais fácil de medir e a primeira a passar. O prazo que vale é o do último lugar físico, e ele é de outra ordem: horas no índice de busca; no banco de origem com pouca escrita, a marca não saiu em cinco horas, e só uma reescrita agendada põe um teto.
- **Cada lugar precisa de uma sonda e de um controle.** Sem controle positivo, um zero diz pouco. Na nossa série de desenvolvimento, que não tinha controles, os zeros do índice de busca e do Kafka ficam com essa ressalva.
- **Se o objetivo é zero na tabela, só a reescrita serviu.** O VACUUM não garantiu zero em nenhuma das nossas rodadas, então ele não é alternativa à reescrita para esse objetivo; ele serve para limpar o índice vetorial e liberar espaço, a um custo que cresce com o volume (46 min e 27,5 GB de WAL a 1%). O que a fração esquecida por vez decide é o custo da reescrita por pessoa: reescrever para poucas pessoas custa a tabela inteira do mesmo jeito, então esquecer em lote divide esse custo.
- **O WAL e o backup decidem o prazo real.** Com arquivamento de WAL ou backup ligados, o prazo do esquecimento passa a ser o prazo de retenção deles. Um sistema que promete esquecer precisa declarar esse número.
- **Com a chave no mesmo Postgres, a cifragem por pessoa troca o problema do dado pelo da chave.** Guardar a chave fora do banco é o próximo desenho a medir, não uma conclusão deste texto; e ele não resolve o custo de escrita e de leitura que medimos.

## 7. Trabalho relacionado

**Forense de banco de dados.** Stahlberg, Miklau e Levine mostraram em 2007 que sistemas de banco guardam registros apagados em páginas, no log de transação e em índices, e propuseram remoção segura e expurgo do log ([SIGMOD 2007](https://www.cs.umass.edu/~miklau/assets/pubs/sigmod2007LMS/stahlberg07forensicDB.pdf)). Wagner e colegas reconstroem o conteúdo das páginas do banco, inclusive registros apagados, e o comparam com o log para detectar e rastrear invasões ([Digital Investigation 22, 2017, cópia no repositório público da NSF](https://par.nsf.gov/servlets/purl/10039814)). Este texto não acrescenta mecanismo a essa linha; acrescenta a medida numa pilha atual, com controles, e o custo de cada forma de limpar em 5 milhões de linhas.

**Proteção de dados e sistemas.** Shah e colegas analisaram o que o GDPR exige da camada de armazenamento ([HotStorage 2019](https://arxiv.org/abs/1903.04880)), e Shastri e colegas criaram um benchmark de cargas de proteção de dados e mediram Redis e PostgreSQL modificados, com perda de desempenho de até cinco vezes ([PVLDB 2020](https://arxiv.org/abs/1910.00728)). Eles medem o custo de cumprir; aqui medimos se o dado sumiu dos arquivos.

**Remoção persistente em outras estruturas.** Sarkar e colegas definem a latência de persistência da remoção em árvores LSM (estrutura de armazenamento por fusão de níveis): o tempo entre o registro de remoção e a compactação que de fato tira o dado, potencialmente sem limite ([Lethe, SIGMOD 2020](https://arxiv.org/abs/2006.04777)). É o mesmo problema dos relógios que medimos, em outra estrutura. O tópico compactado do Kafka tem a mesma forma: o registro de remoção só some depois da compactação e do prazo `delete.retention.ms` ([documentação de compactação](https://docs.confluent.io/kafka/design/log_compaction.html)). O roteador de outbox do Debezium, que publica no Kafka os eventos gravados na tabela de saída, tem uma opção para emitir tombstone quando o evento vem sem conteúdo ([roteador de outbox](https://debezium.io/documentation/reference/stable/transformations/outbox-event-router.html)); se ninguém publica o tombstone, o registro de remoção fica no tópico sem prazo.

**Postgres.** A documentação diz que o VACUUM padrão remove versões mortas e marca o espaço para reuso sem devolvê-lo ao sistema operacional, e que o VACUUM FULL grava uma cópia nova da tabela sem o espaço morto e exige trava exclusiva sobre ela ([PostgreSQL 18, VACUUM de rotina](https://www.postgresql.org/docs/18/routine-vacuuming.html)). A documentação não fala de esquecimento; nossas medidas mostram o efeito disso sobre ele.

**Cifragem por pessoa em sistemas com eventos.** "Crypto-shredding" (cifrar o dado de cada pessoa e apagar a chave) e "payload esquecível" (tirar o dado sensível do evento e guardá-lo à parte) são dois padrões descritos para logs de eventos imutáveis ([Verraes, crypto-shredding](https://verraes.net/2019/05/eventsourcing-patterns-throw-away-the-key/); [Verraes, payload esquecível](https://verraes.net/2019/05/eventsourcing-patterns-forgettable-payloads/)). A página do crypto-shredding traz, numa atualização, a observação de um leitor de que, pelo GDPR, dado pessoal cifrado continua sendo dado pessoal; ela não diz onde guardar a chave. Nossa medida acrescenta um detalhe de operação: a chave apagada num Postgres fica no WAL como qualquer outro dado.

Não achamos relato com dado próprio que medisse, numa só pilha com eventos, o tempo lógico, o resto físico com controles e o custo de cada limpeza. A busca foi feita por nós e pode não ter achado relatórios técnicos de empresas.

## 8. Limitações

- **Amostra e repetição.** 20 sondas e 5 controles por momento, uma execução por célula, sem intervalo de confiança calculado para as contagens. A variação de 1 a 20 de 20 na tabela depois do VACUUM não tem causa confirmada; entre as rodadas mudaram a preparação da base, o corte de remoção (26.730 transações atrás, contra 0), possivelmente o `fillfactor`, e não se sabe se havia slot de replicação parado. Fecharia a dúvida um experimento 2 por 2, em 1 milhão de linhas num computador comum (rodar ou não o `VACUUM ANALYZE` antes; gravar ou não a marca), com cinco conjuntos de sondas e leitura de páginas pela extensão `pageinspect`. Não foi feito. **Atualização de 24/12/2026:** foi feito, em 1 milhão de linhas. Gravar a marca basta para levar o resto de 4 a 8 para 19 ou 20 de 20, e a posição das linhas na página previu cada cópia que sobrou. O 1 de 20 não se repetiu e continua sem causa ([resultado](sonda/fase-1/resultado.md)).
- **Configuração única.** Postgres 18.7, compressão `pglz`, sem arquivamento, réplica ou backup. O zero do WAL vale só nessa configuração. Com arquivamento ou backup, o prazo é o da retenção deles, que não medimos. **Atualização de 25/12/2026:** foi medido, em 100 mil linhas e contando o tempo em ciclos. Com `VACUUM FULL`, o dado das sondas saiu do repositório junto com o último backup anterior à limpeza: 6 ciclos num backup diário e de 9 a 13 num semanal, os dois anunciados como 7. Com `VACUUM`, não saiu até o fim da medida, porque cada backup novo leva o resto da tabela. Detalhes em [`sonda/fase-2/resultado.md`](sonda/fase-2/resultado.md). **Atualização de 25/12/2026:** a réplica física foi medida, em 100 mil linhas. Em dia, nenhuma sonda apareceu na tabela ou no índice dela sem aparecer também no primário. Enquanto não aplicou a limpeza, ela guardou o dado inteiro, e o WAL dela ainda o tinha no fim da medida. Detalhes em [`sonda/fase-3/resultado.md`](sonda/fase-3/resultado.md).
- **Sensibilidade da sonda.** Controles positivos só nas séries de 5 milhões; no WAL, a sonda achou 4 de 5 controles na maior parte dos momentos e 1 de 5 depois do VACUUM. A série de desenvolvimento não tem controles, e uma marca nunca foi vista pela sonda do banco da busca.
- **Ressurreição incompleta.** A fila de falhas estava vazia, então reprocessá-la não testou nada; das três vias de ressurreição, duas foram exercidas.
- **Meta trocada.** Na série de desenvolvimento, a meta de 1 h do Postgres de origem foi trocada por 24 h depois de reprovada; contamos pela meta original.
- **Máquinas diferentes.** Na terceira série, as células particionadas e as únicas rodaram em máquinas diferentes; a comparação de 17% mistura partição e máquina.
- **O que a sonda lê.** Arquivos da tabela, do índice e do diretório do WAL. Não lemos o dispositivo nem os blocos que o sistema de arquivos liberou depois do VACUUM FULL e do `pg_repack`, que não são sobrescritos na hora. "Zerou" vale para os arquivos lidos.
- **Forma do dado.** "Sumir" é a assinatura em bytes do vetor (e do texto, na terceira série) não aparecer. Outras formas derivadas (agregados, vetores de outro modelo, trechos do texto) não foram procuradas. A sonda de texto no WAL não funciona com `pglz` e ficou sem conclusão.
- **Dado sintético.** Para o vetor, a assinatura não depende de o dado ser real. Para o texto, texto real comprime de outro jeito, e isso pode mudar o que aparece em claro.
- **Séries que não se somam.** A série de desenvolvimento roda os serviços completos; as de 5 milhões rodam só o banco, com o mesmo `UPDATE` de anulação. Versões e dias diferentes. Não há linha do tempo única do esquecimento.
- **Cifragem.** Só com a chave no mesmo cluster. Custo de escrita medido numa amostra de 500 mil linhas, não na carga completa.
- **Não medidos:** backup, WAL arquivado, réplica, logs, métricas e traços, fila de falhas, prazo real do tombstone no Kafka, cópia num provedor de modelo de linguagem. Num dos tópicos, a leitura do código prevê que o registro de remoção fica sem prazo, porque nenhum tombstone é publicado nele; isso não foi lido no broker.
- **Escala.** A comparação de métodos cobre 0,01%, 0,1% e 1% em 5 milhões. Não medimos o esquecimento em 10 milhões ou mais.
- **Protocolo em peças.** As três séries foram congeladas em momentos diferentes e são reunidas, depois das rodadas, neste texto.
- **Revisão por agentes de IA.** Os fatos foram conferidos por dois agentes de IA, e não por pessoas: um subagente com papel de administrador de banco de dados e um revisor adversário, também subagente, que não tinha visto o trabalho. Os dois rodaram dentro do laboratório e tinham acesso aos arquivos. Não houve revisão humana além da responsável pelo laboratório, que revisou o texto e aprovou a publicação, e não houve replicação independente. Os dados e os scripts estão abertos (seção 9) para quem quiser contestar.
- **Inconsistência de registro.** Um dos documentos de origem dá um parâmetro de construção do índice (`ef_construction`) de 128 e outro de 200; o registro da execução usa 200.

## 9. Material suplementar e reprodução

**Está no pacote** (pasta [`publico/`](publico/README.md), ao lado deste texto; o `SHA256SUMS` lista o resumo de cada arquivo):

- os **dados brutos como saíram das máquinas** (só seis trechos com referências internas, em três registros de execução, foram trocados por um aviso; nenhum número mudou): a série de resíduo físico em [`publico/dados/residuo-fisico-5m/`](publico/dados/residuo-fisico-5m/) (as sondas por momento em `sondas.jsonl`, os logs do VACUUM e do VACUUM FULL, e o ensaio de 1 milhão de linhas) e a série de métodos em [`publico/dados/metodos-5m/`](publico/dados/metodos-5m/) (uma pasta por máquina, com as células, as sondas, a trava de escrita e o disco);
- **dez scripts** em [`publico/scripts/`](publico/scripts/): as sondas de bytes, os roteiros de cada série (preparação da base, anulação, VACUUM, `pg_repack`, cifragem, processo de medida da trava de escrita, custo de leitura), os dois roteiros do ensaio num computador comum e a imagem do Postgres com o `pg_repack`, com as referências internas retiradas (a lógica não mudou);
- a **régua de cada série**, com a data em que foi congelada, em [`publico/regua.md`](publico/regua.md);
- como rodar o **ensaio de 1 milhão de linhas** num computador comum, sem custo de nuvem, em [`publico/README.md`](publico/README.md).

**Ficou fora**, e o porquê: três scripts de lançamento, vigia e guarda de custo das máquinas alugadas, que dependem da infraestrutura interna do laboratório; a ferramenta da série de desenvolvimento e o relatório bruto dela, que dependem do cluster e da identidade internos (os números dessa série estão só neste texto; o método e a régua dela, em `regua.md`); e os arquivos de uma matriz de custo da busca, que rodou nas mesmas máquinas mas não faz parte deste texto. A construção da base de 5 milhões usa componentes internos que não estão no pacote, de modo que os roteiros de 5 milhões documentam o que foi feito, e o ensaio de 1 milhão é o que se reproduz sem eles.

**Custo.** A série de resíduo físico usou cerca de 5,3 h de máquina (cerca de R$ 9 pelo preço de tabela); a de métodos, 16,2 h em duas máquinas (cerca de R$ 27,54). A série de desenvolvimento não teve custo de nuvem.

## 10. Conclusão

Num sistema com eventos, esquecer tem duas medidas. A lógica (nenhuma API devolve o dado) passou em segundos, com carga, e sem ressurreição nas duas vias exercidas. A física não passou com os métodos de rotina: a anulação não apaga, o VACUUM limpa o índice e deixa resto na tabela e no WAL, e só a reescrita da tabela zerou a tabela e o índice, a um custo em tempo que quase não cai quando se esquece menos gente. O WAL zerou nas reescritas de tabela única, sem arquivamento, e não nas particionadas. A cifragem por pessoa, com a chave no mesmo banco, troca o problema do dado pelo da chave. Quem declara um prazo de esquecimento precisa de uma sonda com controle em cada lugar, inclusive nos que este texto não mediu: backup, WAL arquivado e logs.
