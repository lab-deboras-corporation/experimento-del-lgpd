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
