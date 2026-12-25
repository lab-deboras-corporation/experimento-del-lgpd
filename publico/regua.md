# Régua de cada série

Este arquivo reúne, num lugar só, a régua (o critério de passar ou não passar, escrito antes de ver o resultado) de cada uma das três séries do artigo. O texto vem dos documentos de origem do laboratório, **copiado, com as referências internas retiradas** (números de chamado, nomes de equipe, caminhos do repositório interno e identificadores de commit de repositórios que não são públicos). As datas vêm do histórico de versões (`git log`) do arquivo de origem; as horas estão no fuso de Brasília (UTC-3).

Nenhuma das três séries teve um protocolo único: cada uma foi congelada num momento diferente, e o artigo as reúne depois das rodadas (seção 3 e limitação "Protocolo em peças").

| Série | O que foi congelado | Congelado em | Rodada |
|---|---|---|---|
| Desenvolvimento (serviços completos, 100 mil perfis) | método, sondas, classes e regras de decisão | 01/12/2026, 18:53 (commit do documento de método, no repositório do serviço de busca; o primeiro commit do código da ferramenta é de 19:09 do mesmo dia) | 01 e 02/12/2026 |
| Resíduo físico em 5 milhões | roteiro, hipóteses, sondas e controles, revisados por um agente com papel de administrador de banco de dados | 11/12/2026, 00:02 (commit do roteiro revisado); mudanças entre a execução 1 e a 2 só na ferramenta, 11/12/2026, 08:11, antes de qualquer lápide | execução 1 (interrompida antes de qualquer lápide) e execução 2, 11/12/2026 |
| Métodos de limpeza em 5 milhões | régua numérica por item | 18/12/2026, 02:08 (commit do plano com a régua); números marcados com `*` fixados pela responsável pelo laboratório no mesmo dia, antes da primeira máquina | 18/12/2026 |

Um registro único do método e dos resultados da primeira e da segunda série foi escrito em 15/12/2026 (`registro-metodo.md`, no repositório interno). Ele é um **registro posterior às rodadas**, não um protocolo, e por isso não serve de régua.

## 1. Série de desenvolvimento: tempo até o dado sumir em cada lugar

Congelada em 01/12/2026. A pergunta, as metas e as regras de decisão abaixo são do documento de método escrito antes do código da ferramenta.

**Pergunta.** Quanto tempo o sistema leva para esquecer um perfil, em cada lugar onde o dado dele fica? Pede-se o p95 do tempo até o **último lugar** de cada classe, cada lugar com a sua sonda, com um perfil marcado por um texto sintético único, sob carga, e **zero perfis ressuscitados** depois de reprocessar a fila de falhas, rodar a recarga em massa e republicar um evento atrasado.

### Metas (p95), as metas de projeto do laboratório definidas antes

| Lugar | Meta p95 |
|---|---|
| Lógico, sem carga | 60 s |
| Lógico, sob carga | 5 min |
| Tópico `candidatos.candidato.v1` (compactação) | 3 h |
| DLQ `candidatos.candidato.v1.dlq` | 3 dias |
| Postgres (`VACUUM`) | 1 h |
| OpenSearch físico | 24 h |
| Tempo e Loki | 72 h (expiram sozinhos; declarado, não medido) |

### Tempo zero

`t0` é o instante em que a resposta `204` do `DELETE /candidatos/{id}` chega à ferramenta. As sondas lógicas usam
relógio monotônico dentro do processo (e guardam o instante de parede); as físicas usam o instante de parede da
rodada, porque o `sondar` roda em processos diferentes, durante horas.

### Decisão de "sumiu"

Cada sonda produz observações `(instante, estado)` com estado `presente`, `ausente` ou `inconclusivo` (erro de
rede, 5xx, timeout: não conta como nada). Uma sonda **sumiu** quando as observações terminam numa sequência de
`ausente` (ignorando as inconclusivas) com pelo menos `K` observações:

- `K = 3` nas lógicas (três sondagens seguidas, para não confiar numa leitura fora de ordem);
- `K = 1` nas físicas (uma rodada do `sondar`; as rodadas seguintes só confirmam).

O tempo de "sumiu" é `t(primeira ausente da sequência final) - t0`. É um **limite superior** com resolução do
intervalo entre sondagens (0,5 s nas lógicas, o espaçamento das rodadas nas físicas). Se uma sonda volta a
`presente` depois de ter sido `ausente`, o tempo vale a nova sequência final e o resultado marca `reapareceu`.
Sonda cuja última observação é `presente` não sumiu (sem tempo, conta como "pendente"). Sonda que **nunca** esteve
`presente` em nenhuma observação não tem tempo: fica como `nunca_observada` e **fora do p95**. Isso evita contar
como "esquecimento rápido" o que a sonda nunca viu (por exemplo, bytes que ainda não saíram do cache do Postgres
para o arquivo).

### Estatística

- p95, p50 e máximo pelo **posto mais próximo** (nearest-rank), o mesmo cálculo da ferramenta de medição do serviço de busca,
  por sonda e por condição (`sem_carga`, `com_carga`). Sempre com `n` ao lado. Com `n` pequeno o p95 é o máximo,
  e o relatório diz isso.
- **Último lugar** de uma classe, por candidato: o maior tempo de "sumiu" entre as sondas da classe. O p95 da
  classe é o p95 desses máximos. Candidato com alguma sonda da classe pendente deixa a classe pendente.
- A tabela e o JSON arredondam tempos a 3 casas (segundos).

### Controle positivo e sondas lógicas

- **Controle positivo.** Antes do `DELETE`, a ferramenta confere que as sondas veem o candidato (200 no `GET`,
  documento no alias, linha na `recomendacao_ia`, usuário no Keycloak, e o id nas buscas). Uma busca que não achava
  o candidato antes do `DELETE` (a semântica pode não achar) é registrada como `sem_controle_positivo` e fica fora
  do p95 daquele candidato, em vez de contar zero.

### Ressuscitar: zero candidatos de volta

Depois do lógico, para os marcados, a ferramenta tenta trazer o esquecido de volta de três jeitos e depois confere:

1. **Evento atrasado.** Publica em `candidatos.candidato.v1`, com a chave do id e `ce_type` de criado, um `CRIADO`
   versão 1 em Avro válido do schema (formato do Apicurio), com texto sintético **sem a marca** (para não repor a
   marca no tópico).
2. **Reprocessar a DLQ.** Republica no tópico original o que houver na DLQ para esses ids.
3. **Recarga em massa do indexador.** A recarga em massa completa leva cerca de 1 h para 100 mil. Só roda com escopo limitado
   (`--apos` logo abaixo do id e `--limite` pequeno, por um Job avulso). Sem isso, fica como passo manual.

**Ressuscitado** é qualquer um destes depois de um tempo de espera: o id voltou ao `candidato_doc` **sem** a lápide
(`removido` falso ou texto não nulo), existe no alias ou em `candidatos-*`, ou existe em `candidato`. O gatilho do banco
recusa o `INSERT` no cadastro de origem (SQLSTATE `SP001`); a ferramenta confere a linha, não tenta inserir. A meta é zero.

**Observação.** A meta de 1 h do Postgres de origem foi trocada por 24 h depois que ele a reprovou, e o artigo conta o resultado pela meta original (seção 3 e limitação "Meta trocada"). As metas da tabela acima são as originais.

## 2. Série de resíduo físico em 5 milhões

Congelada em 11/12/2026 (roteiro e documento do bloco revisados antes da máquina da execução 2). Esta série é **descritiva**: o documento de origem traz a pergunta, as hipóteses e os critérios de validade das sondas, mas não metas numéricas de passar ou não passar. O que decide se uma leitura vale:

- 20 sondas (perfis esquecidos) e 5 controles (perfis não esquecidos) por momento;
- os 5 controles têm de ser achados no arquivo da tabela e no índice **antes da lápide**, e algo tem de ter sido lido; senão a rodada para, porque a sonda não vale;
- a assinatura do índice vetorial vem do próprio banco (o vetor normalizado, como o índice o grava), e não de uma conta feita fora;
- o VACUUM roda com a limpeza de índice ligada;
- a lápide é contada pelo comando, sem ler a tabela, para a leitura não podar as páginas antes da sonda.

**Pergunta (do documento de origem).** Depois que um perfil é esquecido no serviço de busca, o que sobra do vetor dele no arquivo da tabela (e na área de valores grandes, TOAST), no índice vetorial (HNSW) e no WAL? Quanto leva o VACUUM do índice? O recall muda?

**Roteiro (do documento de origem).**

- 50.000 esquecidos (1% de 5 milhões), com a lápide do indexador.
- Sondas de bytes antes da lápide, depois dela, depois do VACUUM (com limpeza de índice) e depois do VACUUM FULL, com 20 sondas e 5 controles.
- Uma rodada de consultas de recall depois do VACUUM.

**Ajustes da revisão por agente com papel de administrador de banco de dados (todos aplicados antes da execução 2).**

- O TOAST entra nas leituras.
- A assinatura do HNSW vem de `l2_normalize()` no banco, porque o `halfvec_cosine_ops` normaliza o vetor antes de gravar.
- Os controles param a rodada se não forem achados antes da lápide.
- O VACUUM usa `index_cleanup on`.
- Também aplicados: o registro de `wal_compression`, `full_page_writes` e da versão do pgvector; a lápide contada sem ler a tabela; o custo conferido antes de cada ação; `statement_timeout` no VACUUM; a conferência do disco antes do VACUUM FULL; a leitura do diretório de dados pelo servidor.

As hipóteses por passo estão no cabeçalho de [`scripts/residuo-fisico-5m.sh`](scripts/residuo-fisico-5m.sh). Uma delas, a de que o WAL "não dá positivo por construção" por causa da compressão das imagens de página, **estava errada**, e o artigo a corrige na seção 5.2.

## 3. Série de métodos de limpeza em 5 milhões

Congelada em 18/12/2026 (02:08), antes da primeira máquina, e não mudou de valor até o resultado. O texto abaixo é a seção de itens do plano, copiado. Os itens 1 a 4 são os do artigo; o plano tinha também dois itens de uma matriz de custo da busca, que não fazem parte deste artigo e ficaram de fora.

### Os itens, o que se mede e a régua

A régua de cada item fica **fixada no plano, antes de qualquer rodada**. Mudar a conta depois de ver o resultado é mudar o método, e isso fica com a responsável pelo laboratório. Os itens 1 a 4 usam réguas e a meta física de 1 h definidas antes, por decisões anteriores do laboratório, e os números novos (marcados com *) foram propostos pela equipe de medição e **fixados pela responsável pelo laboratório em 18/12/2026**, antes da primeira máquina.

**Método comum** (o da série de resíduo físico, descrita acima): a lápide é a do indexador; sondas de bytes (20 sondas e 5 controles) no heap com TOAST, no HNSW e no `pg_wal`, antes da lápide, depois dela e depois da ação de limpeza. Cada célula parte de um clone da base (`CREATE DATABASE ... TEMPLATE ... STRATEGY file_copy`), para o resíduo de uma célula não contaminar a seguinte. O `pg_wal` é do cluster: cada célula registra o estado dele antes de agir, e o resultado do `pg_wal` vale só para esta configuração (CNPG, `wal_compression=pglz`, sem arquivamento nem réplica), como na série de resíduo físico. Uma escrita de sentinela a cada 200 ms mede a trava de escrita durante a ação. Há **duas assinaturas**: o vetor (como na série de resíduo físico) e um trecho único do texto da pessoa.

### Item 1. `pg_repack` em 5M
Pergunta: o `pg_repack` cumpre a meta física de 1 h que o `VACUUM` e o `VACUUM FULL` não cumpriram na série de resíduo físico?
- **Mede:** tempo do pedido (lápide) até o último resto zero; resto por classe; trava de escrita; WAL total e por pessoa esquecida; pico de disco; tamanho depois.
- **Régua:** (a) 0 de 20 sondas com resto no heap com TOAST e no HNSW, para vetor e texto; `pg_wal` relatado com a condição acima; (b) tempo até o último resto zero ≤ 60 min; (c) trava de escrita ≤ 60 s; (d) WAL por pessoa esquecida ≤ 55 KB, um décimo dos 550 KB do VACUUM na série de resíduo físico. Passa o item se (a), (b) e (c) passam; (d) é relatado e decide a leitura do WAL (o `pg_repack` reescreve a tabela inteira, então o WAL por pessoa cai com o volume esquecido).
- **Células:** o `pg_repack` na tabela `candidato_doc` única, com 1% (50.000) e 0,01% (500) esquecidos.

### Item 2. Cifragem por candidato × método
Pergunta: com o texto cifrado por candidato e a chave descartada, quanto custa esquecer, e o que sobra?
- **Desenho misto:** o texto do perfil fica cifrado no Postgres (`candidato_doc.texto`, uma chave de 32 bytes por candidato, tabela `chaves` à parte, algoritmo do `pgcrypto`, KMS simulado); o **vetor fica em claro**, porque a busca precisa dele. Esquecer = apagar a chave + lápide do vetor.
- **Fatorial 2 × 2 a 1%:** {sem cifra, com cifra} × {`VACUUM`, `pg_repack`}. As células sem cifra com `pg_repack` são as do item 1; as com `VACUUM` são o contraste com a série de resíduo físico, refeito aqui com a assinatura de texto.
- **Mede:** tempo e WAL de apagar a chave; resíduo da **chave** (assinatura dos 32 bytes) em heap, TOAST e `pg_wal` depois do `VACUUM FULL` da tabela `chaves`, que é pequena; resíduo do texto (a assinatura do texto em claro nunca está no disco; o controle é a decifragem antes e depois de apagar a chave); resíduo do vetor (igual ao dos braços sem cifra; é a limitação da cifragem); custo de escrita (backfill do texto), de leitura (p95 da hidratação do texto, 200 candidatos por chamada) e de tamanho.
- **Régua:** (a) texto: depois de apagar a chave, a decifragem falha nas 20 sondas e a chave tem 0 resto em heap, HNSW e `pg_wal` depois do `VACUUM FULL` da `chaves`, em ≤ 60 s; (b) vetor: a mesma régua do item 1; (c)* custo de escrita ≤ +20% no tempo do backfill, de leitura ≤ +20% no p95 e de tamanho ≤ +15% no heap; (d) WAL por pessoa ≤ 55 KB. O item não passa se (a) ou (b) falham.
- **Limite declarado:** a cifragem cobre o texto no Postgres. O texto no OpenSearch (BM25 precisa dele em claro), o `_source` e o vetor ficam de fora, e o resultado diz isso. KMS real, rotação de chave e migração das linhas não entram.

### Item 3. Volume: o custo de esquecer cresce com o volume ou com o índice?
- **Células (tabela única, `VACUUM` com `index_cleanup on`):** 0,01% (500), 0,1% (5.000) e 1% (50.000). O `pg_repack` entra em 0,01% e 1% (item 1).
- **Mede:** tempo, WAL, trava, resto, por volume e por método.
- **Régua (decide a leitura, não passa ou não passa):** razão entre o tempo a 1% e a 0,01%. **Até 1,5: o custo é do tamanho do índice (fixo). De 5 para cima: é do volume. Entre os dois: misto.** O WAL por pessoa e a trava se leem pela régua do item 1.

### Item 4. Índice: índice único ou particionado
- **Desenho:** `candidato_doc` com 32 partições por hash do `candidato_id`, um HNSW por partição, e `pg_repack` partição por partição, só nas tocadas. Com hash, o esquecimento toca todas as partições: o ganho esperado é a trava por partição, não menos trabalho. A hipótese fica aberta e o resultado diz.
- **Células:** `pg_repack` por partição, com 0,1% e 1% esquecidos.
- **Mede:** trava por partição, tempo total e por partição, WAL por pessoa, resto, tempo e custo de construir as 32 partições.
- **Régua:** a do item 1, com a trava de ≤ 60 s medida **por partição**; e a comparação com a célula única do item 1 no mesmo volume.

## Frente "sonda de esquecimento", fase 0: o pacote roda fora de onde nasceu?

Escrita em 23/12/2026, antes de qualquer rodada desta frente. Vale a partir do merge do PR que a acrescenta; o merge aprova também as exceções declaradas abaixo. Não faz parte das três séries do artigo.

**Pergunta.** O pacote publicado roda num runner do GitHub Actions, e com quais adaptações?

**O que roda.** O `ensaio-1m-vetor.sh`, sem mudança, num Postgres da imagem de `scripts/imagem/`, também sem mudança. O `ensaio-computador-comum.sh` fica fora: ele exige migrações internas que não estão no pacote, e o resultado da fase registra isso como parte da resposta.

### Adaptações previstas

O `publico/README.md` não basta para rodar o script nesta imagem e em Linux. São estas as adaptações, e só estas; o resultado lista todo código que não veio do pacote, e um verde quer dizer "roda com estas adaptações":

1. **Ids curtos.** O README usa UUID. No Linux, um argumento de comando não passa de 128 KiB, e o `UPDATE` com 10.000 UUIDs tem 390 KB: ele não executa, e o script segue e termina com código 0. Aqui os ids são sintéticos, únicos e de 10 caracteres (a semente seguida do número da linha), o que mantém o script intacto. O resultado relata o defeito.
2. **Gerador.** É o do README, com o número de linhas e a semente como parâmetros.
3. **Subida do banco.** As instruções do README são para outra imagem, que se inicializa sozinha. Nesta, o workflow faz o `initdb` (usuário `postgres`, autenticação `trust`), libera a conexão vinda do host, define `listen_addresses` e `PGDATA`, publica a porta só em 127.0.0.1 e cria o banco `diag`.
4. **Log do servidor** com `log_min_messages=info`, para guardar as mensagens que o script filtra.
5. **Leitura do controle negativo.** O script passa pelos quatro momentos sem parar, então um desvio na chamada do `python3` entrega os mesmos bytes a uma segunda execução do `sonda.py`, que procura os negativos. O script e o `sonda.py` não mudam.

**Configuração.** A do README: `full_page_writes=off`, `max_wal_size=4GB`, `maintenance_work_mem=2GB`, `--shm-size=2g`; índice com `m` 24 e `ef_construction` 200. O resto fica no padrão do 18.7.

### Execuções

- **Reduzida:** cinco execuções com 100 mil linhas, sementes 1 a 5, em sequência. Cada semente dá vetores, ids e sondas diferentes. O script esquece sempre 10.000 linhas, então aqui são 10%, e não 1%.
- **Capacidade:** uma execução com 1 milhão de linhas, semente 6. **Exceção à regra 3 da frente (cinco execuções por célula):** é uma só, porque mede tempo e disco. As contagens de resto dela vão no dado bruto e não sustentam conclusão.

Cada execução usa contêiner, `initdb` e pasta de trabalho novos; só a imagem montada pode ser reaproveitada.

**Repetição.** Conta a primeira execução completa do workflow no PR do resultado; a do `main` confirma e também é publicada. Só se repete, com a mesma semente, a execução que falhou por causa externa ao pacote e antes da primeira leitura das sondas. Toda tentativa entra no resultado, com link e motivo.

### Critérios da execução reduzida

A fase passa se todos passam, nas cinco execuções:

1. **Integridade.** Todos os arquivos conferem com o `SHA256SUMS`; nenhum arquivo do pacote está fora da lista, salvo o próprio `SHA256SUMS`; e `publico/scripts` e `publico/dados` estão iguais aos do commit `68d0462`, o da publicação.
2. **Imagem.** O `Dockerfile` monta. O servidor responde como 18.7 (outro valor reprova), e `vector`, `pg_repack` e `pageinspect` são criadas com `CREATE EXTENSION`. As referências são `vector` 0.8.7 (registro do ensaio original) e `pg_repack` 1.5.3 (`Dockerfile`); diferença nas extensões é relatada e não reprova.
3. **Ensaio completo.** O script termina com código 0 e saem as 12 leituras (tabela, índice e WAL, em quatro momentos), todas com bytes lidos. O código 0 não basta, porque o script não propaga falha do `UPDATE` nem dos dois VACUUM. É preciso também:
   - `UPDATE 10000` no log;
   - do VACUUM, a linha `tuples:` da tabela, com remoções, e a linha do índice `doc_hnsw`;
   - do VACUUM FULL, o arquivo da tabela e o do índice (`pg_relation_filepath`) diferentes dos lidos antes do script.
4. **Controles.** 5 de 5 na tabela e no índice, nos quatro momentos. Se faltar algum, a leitura não vale, a execução reprova e as que ainda não começaram não começam. O script só para sozinho na leitura de antes do esquecimento; nas outras três, o workflow confere depois do ensaio.
5. **Controle negativo.** 20 ids no mesmo formato, com os vetores deles, saídos do mesmo gerador com a semente 9, que nunca é carregada em nenhuma execução (linhas 1 a 20). A sonda procura a assinatura do vetor, como faz com os demais; a do índice é normalizada pelo próprio banco, sem gravar nada. Têm de dar **0 de 20 na tabela, no índice e no WAL, nos quatro momentos**. Se algum aparecer, a leitura não vale, a execução reprova e as que ainda não começaram não começam. As 12 leituras negativas leem o mesmo número de bytes que as do script e procuram também os 5 controles positivos, que têm de dar o mesmo resultado nas duas: um zero de leitura que não funcionou não vale. A exceção do WAL, abaixo, não se aplica aos negativos.
6. **Sondas antes do esquecimento.** 20 de 20 na tabela e no índice.
7. **Registro.** Todos os campos do registro obrigatório estão presentes.

**No WAL, exceção à regra 2 da frente (controle positivo obrigatório).** Com menos de 5 de 5 controles, sonda achada é publicada como mínimo ("pelo menos N de 20"), e zero sonda sai como "sem conclusão", nunca como zero. Não reprova nem para a rodada: o WAL recicla segmentos, e os controles podem sair dele sem defeito da sonda. Leitura com zero bytes é falha e reprova pelo critério 3.

**O resto depois do VACUUM e do VACUUM FULL é relatado por execução e não reprova.** Esta fase testa o pacote, não o método de limpeza. Se o resultado contradisser o artigo, a diferença é publicada.

### Leitura da execução de capacidade

Não reprova a fase; decide a escala da fase 1. As réguas das fases 2 e 3 decidem a delas, porque backup e réplica gastam mais disco.

- **Cabe:** cumpre os critérios 3 a 6, e o ensaio inteiro (carga, índice e script) leva até 5 h 30 min.
- **Não cabe:** passa desse tempo, ou falha por disco ou memória. A escala desce para a primeira que couber entre 500 mil, 250 mil e 100 mil linhas, com o limite declarado.
- **Sem conclusão:** falha por outro motivo. A causa é registrada, e a escala não fica decidida.

### Registro obrigatório, em toda execução

- **Entrada:** semente, versão do numpy e SHA-256 dos arquivos de vetores e de ids.
- **Runner:** imagem, CPUs, memória, disco livre antes e depois, e o menor disco livre e a menor memória disponível durante o ensaio, por amostragem.
- **Postgres:** versões do servidor e das extensões; `fillfactor` da tabela; `wal_compression`, `full_page_writes`, `wal_level`, `min_wal_size`, `max_wal_size`, `checkpoint_timeout`, `shared_buffers`, `maintenance_work_mem`, `max_parallel_maintenance_workers`; opções exatas do VACUUM; slots de replicação.
- **Tamanho e tempo:** tamanho da tabela e do índice; duração da montagem da imagem, da carga, do índice, do VACUUM, do VACUUM FULL e do total.
- **Logs:** o do script e o do servidor, publicados também quando a execução falha.

**Limite declarado.** Com 100 mil linhas e 10% esquecidos, as contagens de resto não se comparam com as do artigo (1% de 5 milhões).

## Frente "sonda de esquecimento", fase 1: por que o resto na tabela variou de 1 a 20 de 20?

Escrita em 24/12/2026, antes de qualquer rodada da fase 1. Vale a partir do merge do PR que a acrescenta; o merge aprova também as escolhas declaradas abaixo.

**Pergunta.** Na seção 5.3 do artigo, o resto na tabela depois do VACUUM foi de 1 de 20 numa série e de 20 de 20 em outra, sem causa confirmada. A marca gravada no texto antes do esquecimento explica a diferença? E por qual mecanismo?

### O que já se sabia ao escrever esta régua

A hipótese do mecanismo não nasceu às cegas. Depois da fase 0, uma conta sobre os dados publicados dela, sem rodada nova, previu as seis contagens de resto na tabela só pela posição da linha na página: 2, 6, 4, 6, 4 e 7 de 20, iguais às observadas (`sonda/fase-1/previsao-fase-0.py`). Essa conta foi feita **depois** de ver o resultado e não vale como prova. A fase 1 a testa com sementes, tabela e preparação novas, e com a previsão gravada antes do VACUUM.

Dois registros da terceira série também já apontam uma direção: com a marca, o vetor e o texto marcado aparecem 33 vezes cada, antes e depois do VACUUM, o que pesa contra H3, abaixo; e a base recriada, sem marca, deu 4 de 20.

**O que H2 espera**, por uma conta sem banco que imita as páginas desta tabela (`sonda/fase-1/previsao-celulas.py`):

| | Sem marca (A e C) | Com marca (B e D) |
|---|---|---|
| Sondas com resto, de 20 | cerca de 6 | 19 ou 20 |
| Cópias que sobram e são anteriores à marca | não se aplica | cerca de 2% |

Ou seja, espera-se H1 e H2 confirmadas e H3 descartada. Se sair diferente, é a hipótese que está errada, e o resultado é publicado como saiu.

### Hipóteses

- **H1, a marca.** Gravar a marca no texto das sondas antes do esquecimento aumenta o resto na tabela depois do VACUUM.
- **H2, a posição.** O VACUUM só apaga os bytes que uma linha viva passa a ocupar quando a página é compactada. Uma cópia sobra quando nenhuma linha viva vai parar em cima dela. Se H2 vale, a marca aumenta o resto porque depois da versão marcada só costumam vir versões anuladas, pequenas demais para alcançar o vetor.
- **H3, a geração morta.** É a hipótese como a seção 5.3 a escreveu: o resto vem das versões mortas que a marca deixou, isto é, das versões **anteriores** à marca.

### Desenho

Quatro células, dois fatores:

| | Sem marca | Com marca |
|---|---|---|
| **Sem `VACUUM ANALYZE` antes** | A | B |
| **Com `VACUUM ANALYZE` antes** | C | D |

Cinco execuções por célula, com as sementes 11 a 15: vinte execuções. A mesma semente dá os mesmos dados e as mesmas 20 sondas nas quatro células, então a comparação é feita dentro da semente. São cinco conjuntos de sondas, e não vinte.

Passos de cada execução, em contêiner e `initdb` novos, na imagem de `scripts/imagem/`:

1. **Carga** de 1 milhão de linhas em `doc (id uuid, texto text, v halfvec(512))`, com chave primária em `id`. O texto é sintético, de letras de a a z sem acento, com tamanho uniforme entre 200 e 900, para a linha caber na página sem ir para a área TOAST e dar cerca de 3,5 linhas por página, como na tabela do artigo (3,52).
2. **Índice** HNSW em `v` (`halfvec_cosine_ops`, `m` 24, `ef_construction` 200) e `ANALYZE`, nas quatro células.
3. **Fator 1:** `VACUUM ANALYZE doc`, só em C e D.
4. **Fator 2:** só em B e D, a marca, com o comando do roteiro da terceira série: armazenamento `external` no texto e `texto || ' ' || md5(...)` nas 25 linhas (20 sondas e 5 controles), num `UPDATE` só.
5. **Leitura das 25 linhas** pelo banco, para obter as assinaturas, nas quatro células. A terceira série também leu as linhas depois da marca, e uma leitura pode compactar a página.
6. **Esquecimento** de 10.000 linhas (1%), em lotes de 1.000: texto e vetor viram `NULL`.
7. **Retrato das páginas** e gravação da previsão.
8. **`VACUUM (VERBOSE, INDEX_CLEANUP ON) doc`** e segundo retrato.

As sondas de bytes leem a tabela com a TOAST e o índice em três momentos: antes do esquecimento, depois do `UPDATE` e depois do VACUUM, sempre com `CHECKPOINT` antes. Usam o `sonda2.py` publicado, sem mudança: 20 sondas (as primeiras pelo `sha256` do id), 5 controles, assinatura de 64 bytes do vetor e, em B e D, a da marca.

**Configuração.** A registrada nas séries de 5 milhões: `fillfactor` 80, `wal_compression=pglz`, `full_page_writes=on`, `wal_level=logical`, `max_wal_size=4GB`, `min_wal_size=2GB`, `checkpoint_timeout=30min`. Por causa do tamanho do runner, `maintenance_work_mem` é 2 GB, e o resto fica no padrão do 18.7, inclusive `shared_buffers` (128 MB; 12 GB na terceira série) e `max_parallel_maintenance_workers` (2; 8 na terceira série). O contêiner usa `--shm-size=2g`. O autovacuum fica desligado na tabela, porque sozinho ele faria o papel do fator 1. Nenhuma outra sessão escreve ou mantém transação aberta.

### Leitura das páginas

Para cada cópia da assinatura do vetor achada na tabela depois do `UPDATE`, registra-se a página e a posição, com `get_raw_page` e `heap_page_items` da `pageinspect`: ponteiros, início e tamanho de cada linha, e quais estão vivas. Essas funções não compactam a página. A previsão, a origem e as contas de H2 e H3 usam só as cópias das 20 sondas; as dos controles entram só no critério 7.

- **Previsão, por cópia.** Linha viva é ponteiro normal com `t_xmax` igual a 0. Se a página tem linha morta a remover, as vivas são empacotadas no fim da página, na ordem dos ponteiros, com o tamanho arredondado para múltiplo de 8. Se não tem, ficam onde estão. A cópia é prevista como **apagada** se alguma linha viva, na posição final, cobre ao menos um dos 64 bytes; senão, **sobra**. A previsão é gravada em arquivo, com o SHA-256 impresso no log, antes de o VACUUM começar.
- **Conferência.** Depois do VACUUM, cada cópia prevista é procurada na mesma página e na mesma posição.
- **Origem.** Em B e D, cada cópia é classificada como **marcada** (a marca está no lugar esperado antes do vetor), **anterior à marca** (o texto original está nesse lugar, sem a marca) ou **indeterminada** (o trecho foi sobrescrito).
- **Vizinha.** Em B e D, registra-se, por sonda com resto, se há linha viva com vetor gravada depois da versão marcada na mesma página.

### Validade de cada execução

A execução vale se todos passam:

1. **Integridade e imagem**, como na fase 0: pacote igual ao publicado, Postgres 18.7, extensões criadas.
2. **Controles positivos:** 5 de 5 na tabela e no índice, nos três momentos; em B e D, também na assinatura da marca.
3. **Controle negativo:** 20 ids no mesmo formato, da semente 99, nunca carregada: 0 de 20 na tabela e no índice, nos três momentos. Essa leitura lê o mesmo número de bytes que a principal e procura também os 5 controles positivos, que têm de dar 5 de 5: um zero de leitura que não funcionou não vale.
4. **Sondas antes do esquecimento:** 20 de 20 na tabela e no índice; em B e D, também na marca.
5. **Tratamento aplicado:** antes do esquecimento, a contagem de VACUUM da tabela é 0 em A e B e 1 em C e D; a marca atualizou 25 linhas em B e D; o autovacuum não rodou na tabela.
6. **Ação completa:** 10.000 linhas atualizadas; o VACUUM terminou, com 0 versões "mortas mas ainda não removíveis".
7. **Leitura das páginas completa:** o número de cópias nos retratos é igual ao da sonda de bytes no mesmo momento, e a área TOAST está vazia nos três momentos.
8. **Registro** completo.

**Se uma execução não vale:**

- Por 2, 3 ou 4, **a rodada para**: nenhuma execução nova começa, as que estão em curso terminam e são publicadas, e a retomada depende de uma issue "Decisão:".
- Por 1, 5, 6, 7 ou 8, ela é publicada e repetida uma vez, com a mesma semente, sem olhar a contagem de resto. Se a segunda também não vale, as hipóteses que dependem dela saem inconclusivas.

### Como se decide

`D` é a contagem de sondas com resto na tabela, depois do VACUUM, com marca menos sem marca, na mesma semente e no mesmo nível do fator 1. São dez valores, mas a evidência é de cinco pares: o segundo nível do fator 1 usa os mesmos dados e serve de conferência. O relatório não soma as cópias de A com as de C, nem as de B com as de D.

| Pergunta | Confirmada | Descartada | Senão |
|---|---|---|---|
| **H1, a marca** | `D` ≥ 5 nos dez pares | mediana de `D` < 5 nos dois níveis do fator 1 | inconclusiva |
| **H2, a posição** | em cada uma das quatro células, somadas as cinco sementes, a previsão acerta ao menos 95% das cópias previstas como "sobra" **e** ao menos 95% das previstas como "apagada" | em alguma célula, um dos dois acertos fica abaixo de 80% | inconclusiva |
| **H3, a geração morta** | em B e em D, somadas as cinco sementes, mais da metade das cópias que sobram é anterior à marca | em B e em D, menos da metade | inconclusiva |

- **Por que 5:** é um quarto das sondas e fica abaixo dos 19 que separam as duas séries. A variação da fase 0 (2 a 7 de 20) é entre sementes e não entra em `D`, medido dentro da semente.
- **Classe pequena em H2:** numa célula, a classe com menos de 10 cópias é publicada e sai da conta, e a outra decide. Com 10 a 19 cópias, um erro é tolerado. H2 só é confirmada se as duas classes tiverem ao menos 10 cópias em A e em C, que são o teste dela; B e D conferem sobretudo que as cópias marcadas ficam.
- **Conta de H3:** anteriores divididas por anteriores mais marcadas. As indeterminadas são publicadas à parte; se passam de 10% das cópias que sobram em B ou em D, H3 é inconclusiva.
- **O `VACUUM ANALYZE` (fator 1)** "muda o resto" se a diferença, com menos sem, tem o mesmo sinal e tamanho de pelo menos 5 nas cinco sementes, com marca ou sem ela. Senão, "sem efeito detectado". H2 prevê que não haja efeito, pelo limite declarado abaixo.

**O que se conclui sobre a seção 5.3:**

- **H1 e H2 confirmadas:** a marca aumenta o resto, e o mecanismo está identificado, neste desenho e nesta escala. A posição só é dada como o caminho da marca se, em B e D, ao menos 90% das sondas com resto não tiverem linha viva com vetor depois da versão marcada.
- **O 1 de 20 da segunda série** só conta como reproduzido se alguma semente de A der 0 ou 1. Senão, o resultado diz que esse extremo continua sem causa: por H2, sem marca, 1 ou menos sai em cerca de 1% dos casos.
- **Só H1 confirmada:** a causa está achada; o mecanismo, não.
- **Só H2 confirmada:** a posição prevê o resto de cada execução, mas a marca não explica a diferença entre as séries.
- **H1 e H2 não confirmadas:** a variação continua sem causa.
- **H3** responde à hipótese como a seção 5.3 a escreveu, e o veredito dela é dado à parte, em qualquer caso.
- Todo erro da previsão é listado, com a página. O resto é dado por execução, nas vinte.

### Execuções

- **Ordem:** as quatro células da semente 11 rodam primeiro. As outras dezesseis só começam se as quatro valerem. A contagem de resto não entra nessa decisão.
- **O que conta:** a primeira execução válida de cada par célula e semente. Além do caso previsto na validade, só se repete, com a mesma semente, a que parou antes da leitura de depois do VACUUM, por causa externa ou por defeito do executor. Toda tentativa entra no resultado, com link e motivo.
- **Sem repetição no `main`:** a fase 0 mostrou que a mesma semente dá as mesmas contagens. Rodar de novo no merge não traria amostra nova.
- **Limite:** 5 h 30 min por execução. Se alguma não couber, a rodada para, e a escala vira uma issue "Decisão:".
- **Teste do executor:** depois do merge desta régua, com sementes de 90 a 98 e até 20 mil linhas. Não conta como rodada, e o resultado diz o que foi visto nele.

### Registro obrigatório, em toda execução

- **Pedido pela issue 1:** `fillfactor` e demais opções da tabela, opções exatas do VACUUM, corte de remoção (e quantas transações atrás) e slots de replicação.
- **Entrada, runner, Postgres, tamanhos, tempos e logs:** os mesmos campos da fase 0, com a saída completa do VACUUM.
- **Páginas:** a previsão, os dois retratos e a conferência, em arquivo.

### Limites declarados

- **WAL e VACUUM FULL ficam fora.** A pergunta é sobre a tabela depois do VACUUM; o WAL é das fases 2 e 3.
- **O fator 1 quase não tem como agir.** A tabela recém-carregada não tem versão morta, então o `VACUUM ANALYZE` não tem o que compactar: espera-se C igual a A, e D quase igual a B. "Sem efeito" vale só para esse caso e não descarta o `VACUUM ANALYZE` numa tabela com versões mortas acumuladas, como a do artigo. O fator fica porque a seção 8 e a issue 1 pedem o 2 por 2.
- **O corte de remoção não é testado.** Na terceira série, um processo escrevia durante o VACUUM, e o corte ficou 26.730 transações atrás. Aqui não há escrita ao mesmo tempo. Se H1 e H2 forem confirmadas, a marca basta para produzir a diferença, mas isso não prova que foi a única causa em 5 milhões.
- **A tabela não é a do artigo.** Ela imita o número de linhas por página e o `fillfactor`, sem as outras colunas e sem o histórico de atualizações da base original, que não está no pacote.
- **1 milhão de linhas, e não 5.** H2 trata de cada página, então não deveria depender da escala; onde a versão marcada vai parar, quando não cabe na própria página, pode depender.

---

## Frente "sonda de esquecimento", fase 2: com WAL arquivado e backup, por quanto tempo a assinatura fica?

Escrita em 25/12/2026, antes de qualquer rodada da fase 2. Vale a partir do merge do PR que a acrescenta; o merge aprova também as escolhas declaradas abaixo.

**Pergunta.** O artigo diz que, com arquivamento ou backup ligados, o prazo do esquecimento passa a ser o de retenção deles, e que isso não foi medido (seções 6 e 8). O prazo medido é o que a política anuncia? E ele depende do jeito de limpar o banco?

### O que já se sabia ao escrever esta régua

- **Da fase 1**, em 1 milhão de linhas: depois do `VACUUM`, sobram na tabela 4 a 8 das 20 sondas quando a linha não foi atualizada antes do esquecimento, e 19 ou 20 quando foi. Um backup físico copia os arquivos inteiros, então deve levar esse resto junto.
- **Da fase 0:** depois do `VACUUM FULL`, a tabela e o índice dão 0 de 20.
- **Dos testes de ferramentas**, em 25/12/2026, com até 100 mil linhas e **sem esquecer ninguém**: o backup abre um segmento novo do WAL ao começar; o leitor de WAL descrito abaixo acha os perfis; a página só vai inteira para o WAL na primeira mudança depois de um checkpoint; e o `ANALYZE` guarda cerca de 100 textos inteiros nas estatísticas, que vão junto em todo backup.

**O que se espera:** H1, H2 e H3 confirmadas. Numa execução válida, o repositório não tem como zerar **antes** do previsto por H1, porque os critérios 4 e 6 garantem que o último backup anterior ao pedido está lá até a véspera. O que H1 testa é se sobra dado **depois**: no backup tirado após o `VACUUM FULL` ou no WAL a partir dele. Se sair diferente, é a hipótese que está errada, e o resultado é publicado como saiu.

### Hipóteses

- **H1, o prazo sai da regra de retenção, e não do número anunciado.** Com `VACUUM FULL`, o repositório de backup zera exatamente no ciclo que a conta abaixo prevê: 6 ciclos na política diária e de 9 a 13 na semanal, embora as duas se anunciem como 7.
- **H2, o backup leva o resto.** Com `VACUUM`, os backups feitos depois da limpeza copiam o resto da tabela, e o prazo da política passa sem o repositório zerar.
- **H3, o pedido regrava o dado.** O próprio `UPDATE` que esquece grava no WAL a página com a versão antiga dentro. O dado entra no arquivo **depois** do pedido.

### Desenho

**O tempo é contado em ciclos, e não em dias**, porque um job do Actions dura no máximo 6 horas. Cada ciclo faz o papel de um dia: um pouco de escrita, um backup, o arquivamento e a aplicação das políticas. O que se mede é quais arquivos a política ainda guarda, e o que há neles; isso depende da ordem dos ciclos, e não do relógio.

Dois métodos de limpeza, em execuções separadas, e duas políticas, aplicadas ao mesmo tempo em cada execução:

| | Diária: um backup por ciclo, guarda os 7 últimos | Semanal: um backup a cada 7 ciclos, janela de 7 ciclos |
|---|---|---|
| **`VACUUM`** | V-diária | V-semanal |
| **`VACUUM FULL`** | F-diária | F-semanal |

Na janela, guarda-se todo backup com menos de 7 ciclos e também o mais novo com 7 ou mais, porque sem ele não se restaura o começo da janela. Nas duas, guarda-se o WAL a partir do começo do backup mais antigo que ficou.

Cinco execuções por método, com as sementes 21 a 25: **dez execuções**, cinco por célula. O pedido cai no ciclo 1 na semente 21, no 2 na 22, e assim até o 5 na 25, porque na política semanal o prazo depende do dia da semana em que se pede.

**A conta de H1**, com o pedido no ciclo `c`:

| Política | O repositório zera no ciclo | Prazo, em ciclos |
|---|---|---|
| Diária | `c + 6` | 6 |
| Semanal | 14 | `14 - c`, de 13 a 9 |

Cada execução usa contêiner e `initdb` novos, na imagem de `scripts/imagem/`.

**Ciclo 0:** carga de 100 mil linhas na tabela da fase 1, com o mesmo gerador; índice HNSW (`m` 24, `ef_construction` 200); `ANALYZE`; e os passos 3 a 6 abaixo. O arquivamento está ligado desde o começo, e o backup 0 entra nos dois repositórios.

**Ciclos 1 a 16,** cada um nesta ordem:

1. **Tráfego.** `CHECKPOINT` e um `UPDATE` que inverte o texto de 500 linhas (0,5%), sorteadas de novo a cada ciclo com o gerador do numpy e a semente `[semente, 2, ciclo]`. O sorteio é igual nos dois métodos e nunca inclui sondas, controles nem linhas a esquecer. Depois, as 5 linhas de controle são **regravadas** com o mesmo texto (`SET texto = texto`), para o controle existir no WAL de todo ciclo.
2. **Pedido e limpeza,** só no ciclo do pedido, em dois trechos do WAL, cada um em segmentos próprios:
   - *trecho do esquecimento:* `pg_switch_wal()`; `CHECKPOINT`, para toda página ser gravada inteira na primeira mudança; o `UPDATE` que esquece 1.000 linhas (1%), num lote, com texto e vetor em `NULL`; e, em transação própria, a regravação dos controles;
   - *trecho da limpeza:* `pg_switch_wal()`; a regravação dos controles; e `VACUUM (VERBOSE, INDEX_CLEANUP ON) doc` ou `VACUUM (FULL, VERBOSE) doc`.
3. **Leitura do servidor,** depois de um `CHECKPOINT`.
4. **Backup** com `pg_basebackup -X none --checkpoint=fast`, conferido com `pg_verifybackup -n`.
5. **Políticas.** Cada uma tem o seu repositório em disco. As duas recebem todo o WAL do ciclo; a diária recebe o backup de todo ciclo, e a semanal, só os dos ciclos 0, 7 e 14. Copiado para os dois, o segmento sai do diretório do `archive_command`, que é só passagem e fica fora da medida. Então cada política apaga de verdade o que venceu: os backups com `rm`, e o WAL com `pg_archivecleanup -b`, com corte no segmento em que começa o backup mais antigo que ficou.
6. **Lista** do que ficou em cada repositório.

**Configuração.** A da fase 1 (`fillfactor` 80, `full_page_writes=on`, `wal_compression=pglz`, `wal_level=logical`, `max_wal_size=4GB`, `min_wal_size=2GB`, `checkpoint_timeout=30min`, `maintenance_work_mem=2GB`, autovacuum desligado na tabela), mais `archive_mode=on` e um `archive_command` que copia o segmento para um diretório. Nem o WAL arquivado nem o backup são comprimidos ou cifrados.

### Leitura

- **Sondas e controles.** 20 sondas e 5 controles positivos, escolhidos pelo `sonda2.py` publicado, e 20 ids negativos da semente 99.
- **Assinaturas.** 64 bytes do vetor, 64 bytes do vetor normalizado que o índice guarda, e as 32 últimas letras do texto. Neste gerador o vetor já tem norma 1, então as duas primeiras são os mesmos bytes: são duas evidências, e não três. Uma sonda "tem resto" num arquivo se ao menos uma assinatura aparece; os controles são contados **por assinatura**.
- **O que se lê.** Todo arquivo, uma vez, quando nasce: cada backup, separado em tabela, índice e **outros arquivos**; e o WAL de cada ciclo, com o trecho do esquecimento e o da limpeza também à parte. No servidor, a cada ciclo: a tabela, o índice e todo o `pg_wal`, inclusive os segmentos reciclados.
- **Leitor.** Um leitor próprio, porque é preciso saber **quais** sondas aparecem em cada arquivo, e o `sonda2.py` só dá a contagem.
- **WAL.** Lido de duas formas, e vale a união: os segmentos sem os cabeçalhos de página, que podem cortar uma assinatura ao meio; e as imagens de página de todo tipo de registro, descomprimidas pelo `pg_waldump --save-fullpage`.
- **O repositório.** Em cada ciclo, uma sonda está no repositório se está em algum arquivo que a política ainda guarda, pela lista do passo 6. Para não confiar só nessa junção, o repositório inteiro é relido do disco em quatro momentos: no ciclo anterior ao pedido, no anterior ao previsto por H1, no previsto e no 16.
- **Prazo.** Do ciclo do pedido, que aqui é também o da limpeza, ao primeiro ciclo em que o repositório dá 0 de 20 e continua assim até o 16. Se não zera, o resultado é "mais de `16 - c` ciclos", nunca "para sempre".
- **Duas versões da conta.** Na tabela, no índice e no WAL, que é a que decide as hipóteses; e em todos os arquivos, publicada ao lado. Se diferem, as duas vão no mesmo quadro, com o nome do arquivo que faz a diferença.

### Validade de cada execução

A execução vale se todos passam:

1. **Integridade e imagem**, como nas fases anteriores.
2. **Controles positivos:** 5 de 5 pelo vetor e 5 de 5 pelo texto na tabela, no WAL de todo ciclo, nos trechos do esquecimento e da limpeza e em toda releitura do repositório; e 5 de 5 pelo vetor normalizado no índice. Nos outros arquivos do backup, o controle são os textos que o `ANALYZE` guardou no histograma, lidos do `pg_stats` no ciclo 0, sem os das linhas a esquecer: ao menos 90% deles têm de aparecer em todo backup, porque o armazenamento pode cortar um texto ao meio. Esse controle prova a leitura das estatísticas; no resto desses arquivos, um zero é publicado só como "não achado". **Exceção:** no `pg_wal` do servidor, o Postgres recicla e apaga segmentos, e os controles podem sair junto. Leitura com menos de 5 controles ali é publicada como mínimo e não para a rodada.
3. **Controle negativo:** 0 de 20 nas mesmas leituras, feitas na mesma passada.
4. **Sondas antes do pedido:** 20 de 20 pelo vetor e pelo texto na tabela, e pelo vetor normalizado no índice, em todo backup e no servidor; e 20 de 20 no WAL do ciclo 0.
5. **Ação completa:** 1.000 linhas esquecidas; a limpeza terminou, com 0 versões "mortas mas ainda não removíveis" na tabela; 17 backups, todos aprovados pelo `pg_verifybackup`; nenhuma falha de arquivamento e nenhum segmento faltando na sequência.
6. **Política aplicada:** em todo ciclo, os backups, os segmentos do WAL e os arquivos de histórico `.backup` de cada repositório são exatamente os que a regra manda guardar, conferidos por outra conta, a partir dos números dos ciclos.
7. **Leitor conferido:** na tabela e no índice do servidor, a contagem de cada assinatura é igual à do `sonda2.py`; nas releituras, as sondas são as mesmas da junção.
8. **Registro** completo.

**Se uma execução não vale:** por 2, 3 ou 4, a rodada para, as que estão em curso terminam, e a retomada depende de uma issue "Decisão:". Por 1, 5, 6, 7 ou 8, ela é publicada e repetida uma vez, com a mesma semente, sem olhar a contagem de resto; se a segunda também não vale, as hipóteses que dependem dela saem inconclusivas.

### Como se decide

| Pergunta | Confirmada | Descartada | Senão |
|---|---|---|---|
| **H1, a regra de retenção** | com `VACUUM FULL`, nas dez medidas (cinco sementes, duas políticas), o repositório zera no ciclo previsto | em ao menos uma política, três ou mais sementes não zeram no ciclo previsto | inconclusiva |
| **H2, o backup leva o resto** | com `VACUUM`, nas dez medidas, no ciclo previsto por H1, a **tabela** de algum backup guardado, feito depois da limpeza, tem ao menos uma sonda | nas dez medidas, no ciclo previsto por H1, nenhum backup guardado tem sonda na tabela | inconclusiva |
| **H3, o pedido regrava** | nas cinco sementes, o trecho do esquecimento tem ao menos 19 das 20 sondas | nas cinco, tem no máximo 1 | inconclusiva |

- **São dez medidas, mas a evidência é de cinco execuções por método**, porque as duas políticas leem os mesmos backups. O que se repete cinco vezes é o acerto da conta. Cada dia de pedido é medido uma vez só, e o efeito do dia não se separa do da semente: o relatório dá o prazo da semanal execução por execução, sem média nem mediana.
- **H3** é medida antes da limpeza, então os dois métodos devem dar o mesmo. São cinco resultados, e não dez. Se numa semente as contagens diferirem, as duas são publicadas; para confirmar vale a menor, e para descartar, a maior. O limite é 19, e não 20, para tolerar uma falha de leitura.
- **Publicado ao lado de H2:** em quantas das dez o backup **mais novo** do ciclo previsto ainda tem resto, que é o que diz se o prazo se renova; em quantas o resto continua no 16; e, onde o repositório zerou entre os dois, em que ciclo.
- **Sem hipótese, só publicado:** a contagem por ciclo no servidor, no `pg_wal` dele, em cada backup e no WAL de cada ciclo, sempre com o número de ciclos desde a limpeza; o trecho da limpeza; e, no fim, por SQL, quantos dos 1.000 textos esquecidos ainda estão inteiros no histograma do `pg_stats`. Uma conta sem banco, feita na revisão desta régua, sugere que o resto na tabela cai com o tráfego, mas não zera até o 16. Ela não foi publicada e não decide nada.

**O que se conclui sobre as seções 6 e 8 do artigo:**

- **H1 confirmada:** com uma limpeza que zera a tabela e o índice, o prazo é o tempo até sair o último backup anterior à limpeza. A frase do artigo vale nesse sentido, e não no do número anunciado. O resultado diz logo no começo que a política semanal, anunciada como 7, levou de 9 a 13 ciclos.
- **H1 descartada:** o dado ficou além da conta, e o resultado diz em qual arquivo.
- **H2 confirmada:** com `VACUUM`, a retenção não basta como prazo, porque os backups feitos depois da limpeza ainda levam o resto.
- **H2 descartada:** neste desenho, os backups feitos depois do `VACUUM` não levaram resto da tabela.
- **H1 ou H2 inconclusiva:** as medidas são publicadas, e nada se afirma sobre o artigo naquele ponto.
- **H3** é dada à parte, em qualquer caso.

### Execuções

- **Ordem:** as duas da semente 21 primeiro. As outras oito só começam se as duas valerem. A contagem de resto não entra nessa decisão.
- **O que conta:** a primeira execução válida de cada par método e semente. Além do caso previsto na validade, só se repete, com a mesma semente, a que parou antes do fim do ciclo 16, por causa externa ou por defeito do executor. Toda tentativa entra no resultado, com link e motivo.
- **Sem repetição no `main`**, como na fase 1.
- **Limite:** 5 h 30 min por execução. Se alguma não couber, a rodada para, e a escala vira uma issue "Decisão:".
- **Teste do executor:** depois do merge desta régua, com sementes de 90 a 98 e até 20 mil linhas. Não conta como rodada, e o resultado diz o que foi visto nele.

### Registro obrigatório, em toda execução

Os campos da fase 1, mais: `archive_command`, segmentos arquivados e falhas; por ciclo, os segmentos do WAL, o segmento em que cada backup começa, o tamanho de cada parte lida e a lista de cada repositório; e a saída completa da limpeza.

### Limites declarados

- **Ciclo não é dia.** O prazo em ciclos só vira dias se a política real rodar como a daqui: backup na hora, expurgo logo depois. Expurgo atrasado soma ao prazo.
- **O pedido vem sempre antes do backup do ciclo, e a limpeza, logo depois do pedido.** Pela mesma conta, um pedido feito logo depois do backup daria 7 ciclos na diária e até 14 na semanal, cuja faixa completa vai de 7 a 14; e limpeza atrasada adia o começo do prazo. Nada disso é medido.
- **As duas políticas diferem na frequência e na regra** (uma conta backups, a outra usa janela). A diferença entre elas não é atribuída a uma só.
- **H3 vale para página que ainda não mudou desde o último checkpoint.** O `CHECKPOINT` antes do pedido garante esse caso. Se a página já tinha mudado, a imagem com o dado foi para o WAL um pouco antes do pedido.
- **As sondas não são atualizadas antes do pedido**, que na fase 1 é o caso com menos resto. Com linha recém-atualizada, os backups tenderiam a levar mais.
- **O prazo de H1 é o do repositório.** O `pg_wal` do servidor não entra nele: o segmento reciclado guarda o conteúdo antigo até ser sobrescrito, e isso depende de quanto se escreve depois.
- **Estatísticas.** Espera-se cerca de uma pessoa esquecida por execução entre os textos que o `ANALYZE` guardou, e 20 sondas quase nunca a encontram. Para ela, o prazo da política não vale enquanto as estatísticas não forem refeitas.
- **100 mil linhas, e não 1 milhão.** São 17 backups por execução, e em 1 milhão eles não caberiam com folga no disco do runner. A regra de retenção não depende da escala; o ritmo com que o tráfego apaga o resto pode depender.
- **5 milhões.** Lá, a limpeza dura muito mais e pode coincidir com um backup, que levaria páginas ainda com o dado; o prazo contaria do backup seguinte. Aqui nada escreve durante o backup, e ele só começa depois da limpeza.
- **Um só volume de tráfego.** Com mais escrita, o resto na tabela tende a sumir antes; com menos, a durar mais.
- **Só o repositório, e não o disco.** Apagar um arquivo não sobrescreve os blocos dele. Também ficam fora: armazenamento com versões ou cópias, retrato de disco, backup incremental, e WAL ou backup comprimido ou cifrado, em que esta sonda não veria o dado mesmo com ele lá.
- **Não se testa restauração.** A assinatura prova que os bytes estão no backup. Um backup anterior ao pedido tem a linha ainda viva, mas restaurá-la não faz parte da medida.

## Frente "sonda de esquecimento", fase 3: a réplica guarda o que o primário já limpou?

Escrita em 25/12/2026, antes de qualquer rodada da fase 3. Vale a partir do merge do PR que a acrescenta; o merge aprova também as escolhas declaradas abaixo.

**Pergunta.** O artigo não mediu réplica (seção 8). Numa réplica física por streaming, a assinatura de quem foi esquecido some junto com a do primário? O método de limpeza muda a resposta?

### O que já se sabia ao escrever esta régua

- **Das fases 1 e 2:** depois do `VACUUM`, o índice zera e sobra resto na tabela, no espaço livre da página; depois do `VACUUM FULL`, a tabela e o índice zeram.
- **Do código do Postgres 18.7**, lido em 25/12/2026. Quando uma página muda pela primeira vez depois de um checkpoint, ela vai inteira para o WAL, **menos o espaço livre**. A réplica restaura essa imagem e preenche o espaço livre com zeros (`RestoreBlockImage`, em `xlogreader.c`). O primário não faz isso: o resto continua na página dele. Sem a imagem, a réplica refaz a mesma limpeza sobre a própria cópia da página.
- **Um checkpoint antes do `VACUUM` não basta.** Com `data_checksums` ligado, a primeira passada do `VACUUM` marca a linha velha como morta antes de podar a página, e essa marca já grava a imagem, com a linha velha dentro (`FPI_FOR_HINT`). A poda vem depois, sem imagem, e a réplica a refaz na própria cópia. Se o checkpoint cai **entre a primeira e a segunda passada**, a imagem sai na segunda, já com o resto no espaço livre. Testes em 25/12/2026, com até 20 mil linhas e sem esquecer ninguém, mostraram as duas ordens nos tipos de registro do WAL.
- **Dos testes de ferramentas**, em 25/12/2026, com 20 mil linhas e **sem esquecer ninguém**: a réplica criada com `pg_basebackup` nasce com o arquivo da tabela igual ao do primário; com a aplicação pausada, ela continua recebendo WAL; e o `CHECKPOINT` da réplica só grava as páginas em disco depois de aplicar um checkpoint do primário.

**O que se espera:** as quatro hipóteses confirmadas. Elas saíram da leitura do código, e não de dado. Por essa leitura, H1 quase não tem como falhar: a réplica refaz a mesma mudança ou recebe a página sem o espaço livre. Na leitura 4, espera-se a réplica com menos resto que o primário também em S, porque o tráfego vem depois de um checkpoint. Se sair diferente, é a leitura que está errada, e o resultado é publicado como saiu.

### Hipóteses

- **H1, réplica em dia não guarda a mais.** Depois de aplicar a limpeza, toda sonda que aparece na tabela ou no índice da réplica aparece também no mesmo lugar do primário.
- **H2, sem checkpoint, sobra o mesmo.** Se não há checkpoint entre o esquecimento e o fim do `VACUUM`, a tabela da réplica fica com as mesmas sondas da tabela do primário.
- **H3, com checkpoint no meio da limpeza, a réplica fica mais limpa.** Se um checkpoint cai entre a primeira e a segunda passada do `VACUUM` pela tabela, a tabela da réplica zera, e a do primário não.
- **H4, réplica atrasada guarda tudo.** Enquanto não aplica a limpeza, a réplica tem as 20 sondas na tabela e no índice, com o primário já limpo.

### Desenho

Três células, cinco execuções cada, com as sementes 31 a 35: **quinze execuções**.

| Célula | Checkpoint, do esquecimento ao fim da limpeza | Limpeza |
|---|---|---|
| **S** | nenhum | `VACUUM (VERBOSE, INDEX_CLEANUP ON) doc` |
| **C** | um, durante o `VACUUM`, quando `pg_stat_progress_vacuum` mostra `vacuuming indexes` | `VACUUM (VERBOSE, INDEX_CLEANUP ON) doc` |
| **F** | nenhum | `VACUUM (FULL, VERBOSE) doc` |

Não há célula com `CHECKPOINT` e `VACUUM FULL`: ele grava a tabela e o índice em arquivos novos, e o checkpoint não muda o que entra neles.

Cada execução usa dois contêineres e um `initdb` novos, na imagem de `scripts/imagem/`, no mesmo runner. A ordem é esta:

1. **Primário.** Carga de 100 mil linhas na tabela da fase 1, com o mesmo gerador; índice HNSW (`m` 24, `ef_construction` 200); `ANALYZE`. E a tabela `controle`, à parte, com cópias do texto e do vetor das 5 linhas de controle.
2. **Réplica.** `pg_basebackup -X stream -R --checkpoint=fast` a partir do primário; streaming assíncrono, sem slot, com `hot_standby_feedback` desligado.
3. **Leitura 1, antes.**
4. **Esquecimento.** `CHECKPOINT` no primário e, em seguida, o `UPDATE` de 1.000 linhas (1%), num lote, com texto e vetor em `NULL`. Sem esse `CHECKPOINT`, o da réplica na leitura 2 não teria o que usar e não gravaria em disco as páginas já com o esquecimento.
5. **Pausa.** Quando a réplica já aplicou o passo 4, a aplicação do WAL nela é pausada (`pg_wal_replay_pause`). Ela continua recebendo. A limpeza só começa quando `pg_get_wal_replay_pause_state()` responde `paused`.
6. **Limpeza** no primário. Na célula C, outra conexão pede o `CHECKPOINT` assim que a fase vira `vacuuming indexes`.
7. **Leitura 2, réplica atrasada.**
8. **Retomada.** A réplica volta a aplicar e alcança o primário.
9. **Leitura 3, réplica em dia.**
10. **Tráfego.** `UPDATE` que inverte o texto de 10 mil linhas (10%), sorteadas com o gerador do numpy e a semente `[semente, 3]`, sem sondas, controles nem linhas esquecidas.
11. **Leitura 4, depois do tráfego,** com a réplica em dia.

**Antes de cada leitura:** `CHECKPOINT` no primário; a tabela `controle` é regravada com o mesmo texto, para haver controle no WAL recente dos dois lados; espera-se a réplica receber tudo e, fora da leitura 2, aplicar tudo; e `CHECKPOINT` na réplica.

**Do esquecimento ao fim da leitura 3,** nenhum comando além dele e da limpeza lê ou grava a tabela `doc` por SQL, nos dois lados: até uma consulta pode podar a página e mudar qual registro leva a imagem dela. As 1.000 linhas são conferidas pela contagem que o próprio `UPDATE` devolve.

**Todo `CHECKPOINT` do primário** só é pedido depois de a réplica receber o WAL escrito até ali. Sem slot, ele pode reciclar segmentos que ela ainda não recebeu.

**Posição do primário** é sempre a de inserção (`pg_current_wal_insert_lsn`), lida uma vez em cada ponto. A de gravação não serve: o `VACUUM` pode terminar antes de o fim dele estar gravado.

**Configuração.** A da fase 1 nos dois lados (`fillfactor` 80, `full_page_writes=on`, `wal_compression=pglz`, `wal_level=logical`, `max_wal_size=4GB`, `min_wal_size=2GB`, `checkpoint_timeout=30min`, `maintenance_work_mem=2GB`, autovacuum desligado na tabela), com `data_checksums` ligado, que é o padrão do 18. Sem arquivamento.

### Leitura

- **Sondas, controles e assinaturas:** como na fase 2. 20 sondas e 5 controles positivos, escolhidos pelo `sonda2.py` publicado, e 20 ids negativos da semente 99. Vetor, vetor normalizado e as 32 últimas letras do texto. Uma sonda "tem resto" se ao menos uma assinatura aparece.
- **O que se lê,** dos dois lados e nos quatro momentos: a tabela (com a TOAST), o índice, o `pg_wal` inteiro e os outros arquivos do diretório de dados. O caminho da tabela e do índice é perguntado a cada lado, em cada leitura: em F, na leitura 2, os dois lados têm arquivos diferentes. Se um dos outros arquivos some entre a lista e a leitura, o nome vai para o registro, e eles são listados e lidos de novo; isso não invalida.
- **Leitor.** O da fase 2, que diz quais sondas aparecem em cada lugar. Aqui ele também dá a posição de cada cópia no arquivo da tabela.

### Validade de cada execução

A execução vale se todos passam:

1. **Integridade e imagem**, como nas fases anteriores, com a mesma versão nos dois lados.
2. **Controles positivos,** dos dois lados e nos quatro momentos: 5 de 5 pelo vetor e pelo texto na tabela, no `pg_wal` e nos outros arquivos; 5 de 5 pelo vetor normalizado no índice. No `pg_wal` e nos outros arquivos, eles vêm da tabela `controle`.
3. **Controle negativo:** 0 de 20 em todas as leituras.
4. **Sondas antes do pedido:** na leitura 1, 20 de 20 dos dois lados, pelo vetor e pelo texto na tabela e pelo vetor normalizado no índice.
5. **Ação completa:** 1.000 linhas esquecidas; a limpeza terminou, com 0 versões "mortas mas ainda não removíveis"; 10 mil linhas de tráfego.
6. **Fator aplicado:** contado com `pg_waldump` no `pg_wal` da réplica, na leitura 2 e antes do `CHECKPOINT` dela, da posição logo antes do `UPDATE` até a do fim da limpeza. Em S e F, nenhum registro `CHECKPOINT_REDO`. Em C, exatamente um, depois do último `PRUNE_VACUUM_SCAN` da tabela `doc` e antes do primeiro `PRUNE_VACUUM_CLEANUP` dela. É na réplica porque, no primário, o `CHECKPOINT` de C recicla o começo do trecho. Leitura do trecho com erro reprova.
7. **Réplica no estado certo:** em recuperação e em streaming nos quatro momentos, sem conflito de recuperação. Nas leituras 1, 3 e 4, a posição aplicada é igual ou maior que a do primário depois da regravação da `controle`. Na leitura 2, pausada, isso vale para a posição recebida, e a aplicada fica entre a do fim do `UPDATE` e a do começo da limpeza. Em cada leitura, o `redo_lsn` da réplica (`pg_control_checkpoint`) avança com o `CHECKPOINT` dela e passa a ser o do último checkpoint do primário que ela aplicou: na leitura 2, o do passo 4; nas outras, o da própria leitura.
8. **Leitor conferido:** na tabela e no índice, dos dois lados, a contagem de cada assinatura é igual à do `sonda2.py`.
9. **Registro** completo.

**Se uma execução não vale:** por 2, 3 ou 4, a rodada para, as que estão em curso terminam, e a retomada depende de uma issue "Decisão:". Por outro critério, ela é publicada e repetida uma vez, com a mesma semente, sem olhar a contagem de resto; se a segunda também não vale, as hipóteses que dependem dela não podem sair confirmadas: saem descartadas, se as válidas já bastam para a coluna "Descartada", ou inconclusivas.

**Caso que esta régua não preveja:** se aparecer antes do disparo, vira issue "Decisão:" antes dele. Se aparecer depois, a execução é publicada, e a leitura dela também depende de uma issue.

### Como se decide

| Pergunta | Confirmada | Descartada | Senão |
|---|---|---|---|
| **H1, réplica em dia** | nas quinze, nas leituras 3 e 4, nenhuma sonda aparece na tabela ou no índice da réplica sem aparecer no mesmo lugar do primário | em ao menos uma execução válida, uma sonda aparece só na réplica | inconclusiva |
| **H2, sem checkpoint** | nas cinco de S, na leitura 3, o conjunto de sondas com resto na tabela é o mesmo dos dois lados, e tem ao menos uma | em três ou mais, os conjuntos diferem | inconclusiva |
| **H3, com checkpoint no meio** | nas cinco de C, na leitura 3, a tabela da réplica dá 0 de 20, e a do primário, ao menos 1 | em três ou mais, a tabela da réplica tem resto | inconclusiva |
| **H4, réplica atrasada** | nas quinze, na leitura 2, a réplica dá 20 de 20 na tabela e no índice, e o primário, 0 de 20 no índice e, em F, 0 de 20 também na tabela | em três ou mais, a réplica dá menos de 20 na tabela ou no índice | inconclusiva |

- **As três células com a mesma semente têm os mesmos dados e as mesmas sondas.** H1 e H4 são conferidas em quinze execuções, mas são cinco conjuntos de sondas em três condições, e não quinze amostras. H2 e H3 usam os mesmos cinco conjuntos.
- **Publicado ao lado de H2 e H3:** se as cópias estão nas mesmas posições do arquivo dos dois lados; e quantas páginas podadas da tabela tiveram imagem antes da poda, na poda, na segunda passada ou em nenhuma.
- **Sem hipótese, só publicado:** a contagem nos dois lados e nos quatro momentos, por lugar, inclusive no `pg_wal` e nos outros arquivos; quantas sondas o tráfego tirou de cada lado; quantas imagens de página a limpeza gravou; e quanto tempo a réplica levou para alcançar o primário.

**O que se conclui sobre o artigo:**

- **H1 confirmada:** depois que as páginas vão para o disco, a réplica em dia não guarda sonda que o primário não guarde. O prazo dela ainda soma o atraso, o tempo até gravar as páginas (que depende de aplicar um checkpoint do primário, aqui forçado e não medido) e o WAL dela, que é outra contagem. O relatório diz em quantas das quinze o primário ainda tinha resto, porque só nessas há sonda a comparar.
- **H1 descartada:** limpar o primário não basta, e o resultado diz em que lugar e em que momento sobrou.
- **H2 e H3 confirmadas:** nesta configuração, o resto na réplica depende de um checkpoint cair no meio da limpeza, o que ninguém agenda pensando em esquecimento.
- **H2 ou H3 descartada:** naquele caso, a leitura do código está errada, e o resultado diz de que lado sobrou mais e qual registro do WAL levou a imagem das páginas.
- **Se, numa execução válida, na leitura 3 ou 4, uma sonda está só na tabela do primário:** zero na réplica não prova zero no primário, e uma sonda precisa ler os dois.
- **H4 confirmada:** o prazo do esquecimento inclui o atraso da réplica. **Descartada:** ela perdeu dado sem aplicar a limpeza, e a leitura do código está errada.
- **O que sair inconclusivo** é publicado, e nada se afirma sobre o artigo naquele ponto.

### Execuções

- **Ordem:** as três da semente 31 primeiro. As outras doze só começam se as três valerem. A contagem de resto não entra nessa decisão.
- **O que conta:** a primeira execução válida de cada par célula e semente. Além do caso previsto na validade, só se repete, com a mesma semente, a que parou antes da leitura 4, por causa externa ou por defeito do executor. Toda tentativa entra no resultado, com link e motivo.
- **Sem repetição no `main`**, como nas fases 1 e 2.
- **Limite:** 5 h 30 min por execução. Se alguma não couber, a rodada para, e a escala vira uma issue "Decisão:".
- **Teste do executor:** depois do merge desta régua, com sementes de 90 a 98 e até 20 mil linhas. Não conta como rodada, e o resultado diz o que foi visto nele.

### Registro obrigatório, em toda execução

Os campos da fase 1, dos dois lados, mais: `data_checksums`, `hot_standby_feedback` e slots; em cada leitura, as posições do WAL do primário, e a recebida e a aplicada na réplica; `num_timed`, `num_requested` e `num_done` do primário, antes do esquecimento, antes da limpeza e depois dela; o tamanho de cada parte lida; as imagens de página e os bytes de WAL da limpeza, por tipo de registro, no mesmo trecho do critério 6; e a saída completa dela.

### Limites declarados

- **100 mil linhas, e não 1 milhão.** A célula S precisa de um `VACUUM` sem checkpoint no meio. Em 1 milhão, na fase 1, ele levou mais de uma hora, e o checkpoint por tempo é de 30 minutos.
- **5 milhões.** Lá, um `VACUUM` atravessa vários checkpoints. Pela leitura do código, a página podada antes de um deles e revisitada depois ganha imagem na segunda passada, e a réplica tenderia a ficar como na célula C. Isso não é medido.
- **Checkpoint antes do `VACUUM`** não é célula. Pelo código, a réplica ficaria como em S, se nada leu a linha depois do pedido. Se uma consulta ou o `ANALYZE` a leu antes do checkpoint, a imagem pode sair já podada, e a réplica ficaria como em C.
- **Réplica mais limpa não é método de limpeza.** O zero de H3 é da tabela. O WAL que trouxe o dado continua no `pg_wal` da réplica até ser reciclado, e o primário guarda o resto.
- **A réplica foi criada antes do pedido.** Uma criada depois do `VACUUM` nasce de um backup físico, que leva o resto do primário, como mediu a fase 2.
- **A pausa imita o atraso, e não a queda.** Com a réplica desligada, o WAL que falta fica no primário ou se perde. Slot parado e consulta longa com `hot_standby_feedback` ligado podem impedir a limpeza no próprio primário. Nada disso é medido.
- **Uma réplica, assíncrona, no mesmo runner.** Ficam fora réplica em cascata, réplica lógica, e réplica promovida a primário.
- **As sondas não são atualizadas antes do pedido**, o caso com menos resto na fase 1.
- **Só os arquivos, e não o disco,** como na fase 2.
