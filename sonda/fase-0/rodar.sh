#!/bin/bash
# Uma execução da fase 0: Postgres novo, carga, ensaio-1m-vetor.sh sem mudança e registro. A conferência é do conferir.py.
# Uso: rodar.sh SEMENTE LINHAS SAIDA IMAGEM      (com o ambiente Python de requisitos.txt ativo)
# LIMITE_S: tempo máximo, em segundos (padrão 19800, as 5 h 30 min da régua). Ao passar dele, para, guarda os logs e sai com 143.
set -euo pipefail
SEMENTE=$1 LINHAS=$2 IMAGEM=$4; mkdir -p "$3"; SAIDA=$(cd "$3" && pwd)
AQUI=$(cd "$(dirname "$0")" && pwd); SCRIPTS=$(cd "$AQUI/../../publico/scripts" && pwd)
SEMENTE_NEGATIVA=9; export CONT=fase0-pg PORTA=55433 PY_REAL; PY_REAL=$(command -v python3)
[ "$SEMENTE" != $SEMENTE_NEGATIVA ] || { echo "a semente $SEMENTE_NEGATIVA é a do controle negativo" >&2; exit 2; }
[ -x /usr/bin/time ] && command -v psql >/dev/null || { echo "faltam /usr/bin/time ou psql" >&2; exit 2; }
[ ! -e "$SAIDA/semente.txt" ] || { echo "a pasta de saída já foi usada: $SAIDA" >&2; exit 2; }
! docker container inspect $CONT >/dev/null 2>&1 || { echo "já existe um contêiner $CONT" >&2; exit 2; }
sem_memoria(){ awk '/^oom_kill /{print $2}' /proc/vmstat; }   # processos mortos por falta de memória desde o boot
OOM_INICIO=$(sem_memoria); TRAB=$(mktemp -d); INICIO=$(date +%s); AMOSTRA="" VIGIA="" PASSO=""
sql(){ psql -h 127.0.0.1 -p $PORTA -U postgres -d "${DB:-diag}" -v ON_ERROR_STOP=1 -At "$@"; }
disco_kb(){ df --output=avail -k "$TRAB" | tail -1 | tr -d ' '; }
fim(){ local rc=$?; set +e
  kill $AMOSTRA $VIGIA $PASSO 2>/dev/null
  local disco; disco=$(disco_kb)
  rm -rf "$TRAB/vetores"   # com o disco cheio, abre espaço para gravar as provas
  echo "$disco" > "$SAIDA/disco-depois-kb.txt"; echo $(($(sem_memoria) - OOM_INICIO)) > "$SAIDA/mortos-sem-memoria.txt"
  echo "$rc" > "$SAIDA/codigo-rodar.txt"; echo $(($(date +%s) - INICIO)) > "$SAIDA/total-s.txt"
  docker logs $CONT > "$SAIDA/servidor.log" 2>&1
  docker inspect $CONT --format '{{json .State}}' > "$SAIDA/conteiner.json" 2>/dev/null
  cp "$TRAB"/ensaio/{teste.log,registro.txt} "$SAIDA/" 2>/dev/null
  docker rm -fv $CONT >/dev/null 2>&1; rm -rf "$TRAB"; }
# passo COMANDO: roda em segundo plano e espera, para o sinal do vigia ser atendido na hora, e não no fim do comando
passo(){ local rc=0; "$@" & PASSO=$!; wait $PASSO || rc=$?; PASSO=""; return $rc; }
trap fim EXIT; trap 'exit 143' TERM INT
( trap 'kill $! 2>/dev/null; exit 0' TERM; sleep "${LIMITE_S:-19800}" & wait $!; kill -TERM $$ ) >/dev/null 2>&1 & VIGIA=$!

echo "== registro do runner"
echo "$SEMENTE" > "$SAIDA/semente.txt"; echo "$LINHAS" > "$SAIDA/linhas.txt"; disco_kb > "$SAIDA/disco-antes-kb.txt"
{ echo "imagem=${ImageOS:-local} ${ImageVersion:-}"; echo "cpus=$(nproc)"; echo "cpu=$(sed -n 's/^model name\s*: //p' /proc/cpuinfo | head -1)"
  echo "memoria_kb=$(awk '/MemTotal/{print $2}' /proc/meminfo)"; echo "kernel=$(uname -r)"; echo "docker=$(docker version --format '{{.Server.Version}}')"
  echo "python=$(python3 -V)"; echo "numpy=$(python3 -c 'import numpy; print(numpy.__version__)')"; echo "psql=$(psql --version)"
  echo "imagem_postgres=$(docker image inspect "$IMAGEM" --format '{{.Id}}')"; } > "$SAIDA/runner.txt"
( while :; do printf '%s\t%s\t%s\n' "$(date +%s)" "$(disco_kb)" "$(awk '/MemAvailable/{print $2}' /proc/meminfo)" || true; sleep 5; done ) > "$SAIDA/recursos.tsv" & AMOSTRA=$!

echo "== vetores (semente $SEMENTE, $LINHAS linhas)"
python3 "$AQUI/gerar.py" carga "$TRAB/vetores" "$LINHAS" "$SEMENTE"
( cd "$TRAB/vetores" && sha256sum vetores-000.f16 ids-000.txt ) > "$SAIDA/entrada.sha256"

echo "== Postgres"
docker run -d --name $CONT --shm-size=2g -e PGDATA=/tmp/pgdata -p 127.0.0.1:$PORTA:5432 "$IMAGEM" bash -c '
  initdb -U postgres --auth=trust >/dev/null && echo "host all all all trust" >> "$PGDATA/pg_hba.conf" &&
  exec postgres -c listen_addresses="*" -c unix_socket_directories=/tmp -c log_min_messages=info \
    -c full_page_writes=off -c max_wal_size=4GB -c maintenance_work_mem=2GB' >/dev/null
for _ in $(seq 60); do DB=postgres sql -c "select 1" >/dev/null 2>&1 && break; sleep 1; done
DB=postgres sql -c "create database diag"
sql -c "create extension vector" -c "create extension pg_repack" -c "create extension pageinspect"

echo "== carga e índice"
passo python3 "$AQUI/carga.py" "$TRAB/vetores" $PORTA "$SAIDA/tempos-carga.json"

echo "== registro do Postgres"
arquivos(){ sql -c "select pg_relation_filepath('doc'), pg_relation_filepath('doc_hnsw')"; }
tamanhos(){ sql -c "select pg_table_size('doc'), pg_relation_size('doc_hnsw')"; }
sql -c "select 'server_version', current_setting('server_version') union all select 'extensao ' || extname, extversion from pg_extension
  union all select 'fillfactor doc', coalesce((select option_value from pg_class, pg_options_to_table(reloptions) where oid = 'doc'::regclass and option_name = 'fillfactor'), '100 (padrão)')
  union all select 'slots de replicação', count(*)::text from pg_replication_slots
  union all select name, setting || coalesce(' ' || unit, '') from pg_settings where name in ('wal_compression', 'full_page_writes', 'wal_level', 'min_wal_size',
    'max_wal_size', 'checkpoint_timeout', 'shared_buffers', 'maintenance_work_mem', 'max_parallel_maintenance_workers', 'data_checksums', 'autovacuum')" > "$SAIDA/postgres.txt"
grep -oE 'vacuum \([a-z_, ]+\) doc' "$SCRIPTS/ensaio-1m-vetor.sh" > "$SAIDA/opcoes-vacuum.txt"
arquivos > "$SAIDA/arquivos-antes.txt"; tamanhos > "$SAIDA/tamanhos-antes.txt"

echo "== controle negativo (semente $SEMENTE_NEGATIVA, nunca carregada)"
export NEG_BASE="$TRAB/negativos.json" NEG_SAIDA="$SAIDA/negativos.jsonl"; : > "$NEG_SAIDA"
python3 "$AQUI/gerar.py" negativos "$NEG_BASE" $SEMENTE_NEGATIVA > "$TRAB/negativos.txt"
while IFS='|' read -r id v; do echo "select '$id|' || l2_normalize('$v'::halfvec(512))::text;"; done < "$TRAB/negativos.txt" \
  | sql | python3 -I "$SCRIPTS/sonda.py" normalizadas "$NEG_BASE"

echo "== ensaio-1m-vetor.sh, sem mudança"
rc=0
passo env PATH="$AQUI/desvio:$PATH" VETORES="$TRAB/vetores" A="$TRAB/ensaio" bash "$SCRIPTS/ensaio-1m-vetor.sh" || rc=$?
echo $rc > "$SAIDA/codigo-ensaio.txt"
arquivos > "$SAIDA/arquivos-depois.txt"; tamanhos > "$SAIDA/tamanhos-depois.txt"
exit $rc
