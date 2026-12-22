#!/bin/bash
# Ensaio de 1 milhão de linhas num computador comum: as sondas rodam num Postgres descartável (contêiner, 1M de linhas,
# tabela `doc` descrita no README do pacote) antes de gastar máquina alugada. Confere: os controles são achados no heap e no HNSW (as duas assinaturas valem); o que o
# pgvector desta imagem faz com o vetor no VACUUM; e o comportamento do pg_wal. Esquece 1% (10.000) do 1M,
# zerando o vetor (a tabela doc só tem id, f e v), e procura antes, depois do UPDATE, depois do VACUUM
# e depois do VACUUM FULL. A sonda depois do UPDATE chama `sonda ROTULO` sem o segundo argumento: `${2:-}`.
set -uo pipefail
H=$(cd "$(dirname "$0")" && pwd); : "${VETORES:?pasta com MANIFESTO.json, vetores-000.f16 e ids-000.txt (ver o README do pacote)}"
A=${A:-$PWD/ensaio-1m}; CONT=${CONT:-ensaio-pg}; export A VETORES; mkdir -p $A; cd $A
# Se o Docker não for o padrão da máquina, defina DOCKER_HOST antes de rodar.
P="psql -h 127.0.0.1 -p ${PORTA:-55433} -U postgres -d diag -v ON_ERROR_STOP=1 -At"
V=$A/vetores; mkdir -p $V
python3 -I - <<'PY'
import json, os
m = json.load(open(os.path.join(os.environ["VETORES"], "MANIFESTO.json")))
m["partes"] = m["partes"][:1]; m["total"] = m["partes"][0]["linhas"]
json.dump(m, open(os.path.join(os.environ["A"], "vetores/MANIFESTO.json"), "w"))
PY
for f in vetores-000.f16 ids-000.txt; do ln -sf $VETORES/$f $V/$f; done
python3 -I $H/sonda.py escolher $V 10000 $A/sondas.json || exit 1
lista=$(sed "s/.*/'&'/" $A/sondas.json.alvos | paste -sd, -)
$P -c "select id || '|' || l2_normalize(v)::text from doc where id in ($lista)" | python3 -I $H/sonda.py normalizadas $A/sondas.json || exit 1
$P -c "select 'pgvector', extversion from pg_extension where extname='vector'" -c "show wal_compression" -c "show full_page_writes" | tee $A/registro.txt
$P -c "alter table doc alter column v drop not null" >/dev/null
d(){ docker exec $CONT sh -c "cd \$PGDATA && cat $($P -c "select pg_relation_filepath('$1')")*"; }
sonda(){ $P -c checkpoint >/dev/null
  d doc | python3 -I $H/sonda.py procurar $A/sondas.json heap "$1-heap" - ${2:-} || exit 1
  d doc_hnsw | python3 -I $H/sonda.py procurar $A/sondas.json hnsw "$1-hnsw" - ${2:-} || exit 1
  docker exec $CONT sh -c 'cd $PGDATA/pg_wal && for f in 0*; do cat "$f" 2>/dev/null; done; true' | python3 -I $H/sonda.py procurar $A/sondas.json heap "$1-pg_wal" - || exit 1; }
{
sonda antes --exigir-controles
ids=$(sed "s/.*/'&'/" $A/sondas.json.ids | paste -sd, -)
$P -c "update doc set v = NULL where id in ($ids)"
sonda depois-update
/usr/bin/time -p $P -c "vacuum (verbose, index_cleanup on) doc" 2>&1 | grep -E "^real|index \"doc_hnsw\"|tuples:" 
sonda depois-vacuum
/usr/bin/time -p $P -c "vacuum (full) doc" 2>&1 | grep -E "^real"
sonda depois-vacuum-full
} 2>&1 | tee $A/teste.log
