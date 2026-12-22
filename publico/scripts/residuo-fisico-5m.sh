#!/bin/bash
# Série de resíduo físico em 5 milhões: o que sobra de um perfil esquecido no serviço de busca em 5M, sobre a base de 5M
# (o candidato_doc) e o último índice HNSW já construídos na mesma máquina.
# Roda na máquina alugada, como ubuntu, depois de a construção do índice terminar com FIM OK:
#   PG=… OS=… BU=… PARADA=35 nohup ./residuo-fisico-5m.sh > ~/a7-esquecimento/tudo.log 2>&1 &
# Revisado por um agente com papel de administrador de banco de dados: os ajustes dele estão aplicados.
# A 1ª execução parou na sonda-antes (o ls sem segmento do TOAST); arquivos() foi corrigido. O registro dela mostrou
# wal_compression=pglz, e se escreveu que a classe do pg_wal não dá positivo por construção. Isso estava errado: a execução 2
# achou o vetor no pg_wal (ver o artigo).
#
# O esquecimento é o do produto: a lápide do indexador (repositorio._LAPIDE), um UPDATE que zera texto,
# embedding, embedding_512, vínculos e perfil e marca removido. Não é DELETE: a linha fica, sem dado, com o id e a
# pkey (por desenho, a lápide guarda o id). A versão do indexador usada não tem a V007 (candidatura_vinculo); o roteiro registra a
# migração mais alta e, se a tabela existir, apaga o vínculo como o main do indexador faz.
#
# Passos (o custo é conferido ANTES de cada ação; a sonda que segue uma ação roda sem conferência, para a ação nunca
# ficar sem a leitura dela):
#   registro    versões e parâmetros: server_version, pgvector, wal_compression, full_page_writes, max_wal_size,
#               wal_recycle, checkpoint_timeout, a migração mais alta do indexador, df do PGDATA.
#   escolher    N esquecidos (os primeiros por sha256 do id; N = 50.000, 1% de 5M), 20 sondas entre eles e 5 controles
#               fora deles; a assinatura do heap vem do arquivo de vetores, a do HNSW de l2_normalize() no banco.
#   sonda-antes as procuras no heap, no TOAST, no HNSW e no pg_wal; os 5 controles têm de ser achados no heap+TOAST e
#               no HNSW, e algo tem de ter sido lido: senão o roteiro para (a sonda não vale).
#   lapide      o UPDATE em lotes de 1.000; a contagem vem do "UPDATE n" do psql, sem ler a tabela (uma varredura
#               logo depois podaria as páginas e a sonda-0 mediria lápide + poda).
#   sonda-0     checkpoint e as procuras: o que fica logo depois do esquecimento. Hipótese: o heap e o HNSW guardam
#               as sondas (tupla morta e elemento intacto); o WAL guarda as imagens de página do primeiro UPDATE
#               depois do checkpoint, que têm a tupla antiga (se wal_compression estiver ligado, a classe não dá
#               positivo por construção, e o registro diz isso).
#   vacuum      VACUUM (VERBOSE, INDEX_CLEANUP ON) candidato_doc, com o progresso amostrado a cada 30 s
#               (pg_stat_progress_vacuum): tempo do heap e tempo do reparo do HNSW. Teto: o que resta da parada.
#   sonda-1     as procuras. Hipóteses: a poda compacta a página mas não zera o espaço livre, então o heap pode seguir
#               positivo; no HNSW o pgvector marca o elemento como apagado e (conferir na versão) zera o vetor; o
#               reparo escreve nas páginas de elementos, e os FPIs podem levar vetores ao WAL.
#   e4-depois   uma rodada do E4 em ef_search 100 no mesmo índice (o "antes" é a última rodada da construção anterior, na mesma
#               construção). As vagas perdem os elegíveis esquecidos, e a exata também. Timeout registrado e segue.
#   vacuum-full VACUUM (FULL, VERBOSE): reescreve a tabela e reconstrói o HNSW; antes, confere o disco livre
#               (> 1,5 × heap + TOAST + índices).
#   sonda-2     as procuras nos arquivos novos e no pg_wal.
# Fora daqui (declarado, não medido): os arquivos antigos que o VACUUM FULL solta e os segmentos de WAL reciclados
# deixam blocos no sistema de arquivos e no block volume até serem sobrescritos; o pg_wal reciclado guarda o
# conteúdo antigo até ser reescrito (o `cat` lê esses segmentos); page cache e memória; réplicas (o pg-exp tem uma
# instância); o OpenSearch (o roteiro não aplica o lado OpenSearch da lápide: no produto, o delete só marca o documento,
# e o _source fica no segmento até um merge sem prazo, além do translog); o Kafka e o outbox do candidatos com os
# eventos anteriores do perfil; o banco candidatos (V7 do esquecimento); o backup e o arquivo de WAL do CNPG em dev,
# que seguem a retenção (o pg-exp da VM não arquiva WAL). A conclusão deste roteiro vale só para o serviço de busca.
# As sondas não imprimem id: só contagens.
# Parada: PARADA reais de máquina ligada (padrão R$ 35), pelo /proc/uptime.
set -uo pipefail
: "${PG:?}" "${OS:?}" "${BU:?}"
PARADA=${PARADA:-35}; N=${N:-50000}
A=~/a7-esquecimento; B=~/e4-construcao; E=/var/lib/escala/entrada; H=$(cd "$(dirname "$0")" && pwd)
mkdir -p $A; cd $A
K="sudo k3s kubectl -n orbit-experimento"
sec(){ $K get secret pg-exp-$1 -o jsonpath="{.data.$2}" | base64 -d; }
export BUSCA_DB_URL="postgresql://$(sec busca username):$(sec busca password)@$PG:5432/busca"
export OPENSEARCH_URL=$OS OPENSEARCH_ALIAS=candidatos OPENSEARCH_INDICE=candidatos-v1
export OLLAMA_URL=http://127.0.0.1:11434 OLLAMA_MODELO=qwen3-embedding:0.6b OLLAMA_DIMENSOES=1024
export OIDC_ISSUER=https://idp.exemplo.test/realms/exemplo OIDC_JWKS_URI=http://127.0.0.1:1/certs OTEL_SDK_DISABLED=true UV_FROZEN=1
px(){ $K exec -i pg-exp-1 -c postgres -- "$@"; }
sql(){ px psql -U postgres -d busca -v ON_ERROR_STOP=1 -Atc "$1"; }
# o PGDATA no host (o PV do local-path do k3s), lido com sudo e só lido: mais rápido que o kubectl exec
PV=$($K get pvc pg-exp-1 -o jsonpath='{.spec.volumeName}'); DADOS=$(sudo sh -c "ls -d /var/lib/rancher/k3s/storage/${PV}*/pgdata" | head -1)
[ -n "$PV" ] && [ -n "$DADOS" ] || { echo "FIM COM FALHA sem PGDATA no host $(date -u +%FT%TZ)"; exit 1; }

passo(){ local nome=$1; shift; local t0=$(date -u +%s); echo "== $nome $(date -u +%FT%TZ)"; "$@"; local rc=$?; local t1=$(date -u +%s)
  printf '%s\t%s\t%s\t%s\n' "$nome" "$(date -u -d @$t0 +%FT%TZ)" "$((t1-t0))" "$rc" >> $A/passos.tsv; echo "rc=$rc ${nome} $((t1-t0))s"
  tamanhos "$nome"
  [ $rc = 0 ] || { echo "FIM COM FALHA $nome $(date -u +%FT%TZ)"; exit $rc; }; }
# acao NOME FUNÇÃO…: confere o custo antes (com margem de 0,5 h para a sonda seguinte e a destruição) e roda
acao(){ custo 0.5; passo "$@"; }
custo(){ local h; h=$(awk '{printf "%.2f", $1/3600}' /proc/uptime)
  awk -v h=$h -v p=$PARADA -v m=${1:-0} 'BEGIN{r=h*1.70; printf "custo: %.2f h ligada, ~R$ %.2f\n", h, r; exit (r + m*1.70 > p ? 1 : 0)}' || { echo "PARADA: ~R$ $PARADA de VM $(date -u +%FT%TZ)"; exit 9; }; }
# segundos que restam até a parada, menos 0,5 h: o teto do VACUUM (statement_timeout)
resta_s(){ awk -v p=$PARADA '{s=(p/1.70)*3600 - $1 - 1800; print (s > 600 ? int(s) : 600)}' /proc/uptime; }
toast(){ sql "select coalesce(reltoastrelid::regclass::text, '') from pg_class where oid = 'candidato_doc'::regclass"; }
tamanhos(){ local f=$A/tamanhos.tsv t; t=$(toast)
  [ -s $f ] || printf 'passo\tquando\theap_mb\ttoast_mb\thnsw_mb\tpkey_mb\twal_lsn\tpg_wal_mb\tmortas\tvivas\tupd\tautovacuum\tdisco_livre_gb\n' > $f
  printf '%s\t%s\t%s\t%s\n' "$1" "$(date -u +%FT%TZ)" "$(sql "select pg_relation_size('candidato_doc')/1048576,
    coalesce(pg_total_relation_size(nullif('$t','')::regclass)/1048576, 0),
    coalesce(pg_relation_size(to_regclass('candidato_doc_embedding_512_hnsw'))/1048576, 0),
    coalesce(pg_relation_size(to_regclass('candidato_doc_pkey'))/1048576, 0), pg_current_wal_lsn(),
    (select sum(size)/1048576 from pg_ls_waldir()), n_dead_tup, n_live_tup, n_tup_upd, autovacuum_count
    from pg_stat_user_tables where relname = 'candidato_doc'" | tr '|' '\t')" "$(sudo df -BG --output=avail "$DADOS" | tail -1 | tr -dc 0-9)" >> $f; }

registro(){ sql "select 'server_version', current_setting('server_version') union all
    select 'pgvector', extversion from pg_extension where extname = 'vector' union all
    select name, setting from pg_settings where name in ('wal_compression', 'full_page_writes', 'wal_level', 'max_wal_size',
      'min_wal_size', 'wal_recycle', 'checkpoint_timeout', 'autovacuum_vacuum_scale_factor', 'autovacuum_vacuum_threshold') union all
    select 'reloptions', coalesce(array_to_string(reloptions, ','), '') from pg_class where oid = 'candidato_doc'::regclass union all
    select 'migracao_indexador', max(nome) from schema_migracoes union all
    select 'candidatura_vinculo', coalesce(to_regclass('candidatura_vinculo')::text, 'ausente') union all
    select 'toast', '$(toast)'" 2>&1 | tee $A/registro.txt | grep -v '^$'
  sudo df -h "$DADOS" | tee -a $A/registro.txt
  grep -q '^pgvector|' $A/registro.txt; }
escolher(){ python3 -I $H/sonda.py escolher $B/vetores-5m $N $A/sondas.json || return 1
  local lista; lista=$(sed "s/.*/'&'/" $A/sondas.json.alvos | paste -sd, -)
  sql "select candidato_id::text || '|' || l2_normalize(embedding_512)::text from candidato_doc where candidato_id in ($lista)" \
    | python3 -I $H/sonda.py normalizadas $A/sondas.json; }
lapide(){ python3 -I - "$A/sondas.json.ids" "$(sql "select to_regclass('candidatura_vinculo') is not null")" <<'PY' \
    | px psql -U postgres -d busca -v ON_ERROR_STOP=1 > $A/lapide.log 2>&1 || return 1
import sys
ids = [l.strip() for l in open(sys.argv[1]) if l.strip()]
print("set role busca;")
for k in range(0, len(ids), 1000):
    lote = ",".join(f"'{i}'" for i in ids[k:k + 1000])
    if sys.argv[2] == "t":
        print(f"delete from candidatura_vinculo where candidato_id in ({lote});")
    print("update candidato_doc set versao = versao + 1, texto = NULL, embedding = NULL, embedding_512 = NULL,"
          " perfil_publico = false, tenants_vinculados = '{}', vinculos = '{}', modelo = NULL, atualizado_em = now(),"
          f" removido = true where candidato_id in ({lote}) and not removido;")
PY
  local n; n=$(awk '/^UPDATE/{s+=$2} END{print s+0}' $A/lapide.log); echo "lápides: $n"; [ "$n" = "$N" ]; }
# os arquivos de uma relação (o principal e os segmentos .1, .2…), no host
# (o ls de um glob sem segmento sai com erro: por isso o `; true` e a conferência de que o principal existe)
arquivos(){ local rel out; rel=$(sql "select pg_relation_filepath('$1')") && [ -n "$rel" ] || return 1
  out=$(sudo sh -c "ls -d $DADOS/$rel $DADOS/$rel.[0-9]* 2>/dev/null; true")
  echo "$out" | grep -qx "$DADOS/$rel" || { echo "sem o arquivo de $1 em $DADOS/$rel" >&2; return 1; }
  echo "$out"; }
# sonda RÓTULO [--exigir-controles]
sonda(){ local r=$1 ex=${2:-} t fs; sql "checkpoint" >/dev/null || return 1; t=$(toast)
  local ft; fs=$(arquivos candidato_doc) || return 1
  if [ -n "$t" ]; then ft=$(arquivos $t) || return 1; fs="$fs $ft"; fi
  sudo cat $fs | python3 -I $H/sonda.py procurar $A/sondas.json heap "$r-heap+toast" - $ex >> $A/sondas.jsonl || return 1
  fs=$(arquivos candidato_doc_embedding_512_hnsw) || return 1
  sudo cat $fs | python3 -I $H/sonda.py procurar $A/sondas.json hnsw "$r-hnsw" - $ex >> $A/sondas.jsonl || return 1
  sudo sh -c "cd $DADOS/pg_wal && for f in 0*; do cat \"\$f\" 2>/dev/null; done; true" \
    | python3 -I $H/sonda.py procurar $A/sondas.json heap "$r-pg_wal" - >> $A/sondas.jsonl || return 1
  tail -3 $A/sondas.jsonl; }
progresso(){ while sleep 30; do sql "select now(), phase, heap_blks_total, heap_blks_scanned, heap_blks_vacuumed,
    index_vacuum_count, num_dead_item_ids from pg_stat_progress_vacuum where relid = 'candidato_doc'::regclass" >> $A/progresso-$1.tsv 2>/dev/null; done; }
vacuum(){ local s; s=$(resta_s); echo "teto do VACUUM: $s s"; progresso vacuum & local pp=$!
  px psql -U postgres -d busca -v ON_ERROR_STOP=1 -c "set role busca" -c "set maintenance_work_mem = '18GB'" \
    -c "set statement_timeout = '${s}s'" -c '\timing on' -c "vacuum (verbose, index_cleanup on) candidato_doc" > $A/vacuum.log 2>&1
  local rc=$?; kill $pp 2>/dev/null; grep -E 'Time:|index "|tuples:|pages:|canceling' $A/vacuum.log | tail -8; return $rc; }
vacuum_full(){ local livre precisa s
  livre=$(sudo df -BM --output=avail "$DADOS" | tail -1 | tr -dc 0-9)
  precisa=$(sql "select (pg_total_relation_size('candidato_doc') * 1.5 / 1048576)::bigint")
  echo "disco: livre ${livre} MB, precisa ~${precisa} MB"; [ "$livre" -gt "$precisa" ] || { echo "SEM DISCO para o VACUUM FULL"; return 1; }
  s=$(resta_s); echo "teto do VACUUM FULL: $s s"
  px psql -U postgres -d busca -v ON_ERROR_STOP=1 -c "set role busca" -c "set maintenance_work_mem = '18GB'" \
    -c "set max_parallel_maintenance_workers = 3" -c "set statement_timeout = '${s}s'" -c '\timing on' \
    -c "vacuum (full, verbose) candidato_doc" > $A/vacuum-full.log 2>&1
  local rc=$?; grep -E 'Time:|canceling' $A/vacuum-full.log | tail -2; return $rc; }
# a consulta que passa do statement_timeout da API é registrada e o roteiro segue
e4(){ (cd $BU && BUSCA_EF_SEARCH=100 uv run busca avaliar-e4 medir --dados $B/seed-5m --piso 0 --dicionario tudo --mapa $B/vinculos-5m/mapa.json \
    --listas $E/e4-10m/listas.json --dimensoes 512 --coluna embedding_512 --margem 0 --vetores-consulta $E/e4-1m/vetores-consulta.json \
    --saida $A/e4-depois.json) > $A/e4-depois.log 2>&1; local rc=$?; tail -7 $A/e4-depois.log
  if [ $rc != 0 ] && grep -qE 'QueryCanceled|DependenciaIndisponivel' $A/e4-depois.log; then
    printf 'e4-depois\t%s\n' "$(date -u +%FT%TZ)" >> $A/timeouts.tsv; echo "TIMEOUT REGISTRADO e4-depois: o roteiro segue"; rc=0; fi
  return $rc; }

tudo(){
  acao registro registro
  acao escolher escolher
  acao sonda-antes sonda antes --exigir-controles
  acao lapide lapide
  passo sonda-0 sonda depois-lapide
  acao vacuum vacuum
  passo sonda-1 sonda depois-vacuum
  acao e4-depois e4
  acao vacuum-full vacuum_full
  passo sonda-2 sonda depois-vacuum-full
  custo
  echo "FIM OK $(date -u +%FT%TZ)"; }
tudo
