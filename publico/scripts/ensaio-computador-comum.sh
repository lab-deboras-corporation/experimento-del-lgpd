#!/bin/bash
# O ensaio das células da série de métodos num computador comum, num Postgres descartável com a MESMA imagem da máquina de
# teste mais o pg_repack (imagem/Dockerfile), N linhas de candidato_doc (vetores reais, texto sintético), antes de gastar máquina alugada.
# Prova: a imagem, o pg_repack, as sondas (os controles são achados), o clone, a lápide, as ações, a sentinela, a base cifrada
# (e a decifragem), a base particionada, a janela do pg_wal e a conferência das contas. Contêiner descartável,
# porta 55440, nada além dele é tocado. Uso: VETORES=… MIGRACOES=… bash ensaio-computador-comum.sh [N]   (padrão 30000)
set -uo pipefail
H=$(cd "$(dirname "$0")" && pwd); S3=$H
N=${1:-30000}; PORTA=55440; CONT=pg-ensaio; IMG=${IMG:-pg-exp:ensaio}
: "${VETORES:?pasta com ids-000.txt e vetores-000.f16 (ver o README do pacote)}" "${MIGRACOES:?pasta com as migrações V001 a V006 do esquema de candidato_doc}"
A=${A:-$PWD/ensaio}; VENV=${VENV:-$PWD/ensaio-venv}; rm -rf $A; mkdir -p $A; cd $A
# Se o Docker não for o padrão da máquina, defina DOCKER_HOST antes de rodar.
MWM=256MB; MODO=mac; DADOS=/tmp/pgdata; PG=127.0.0.1; export PGPORT=$PORTA; DISCO_MIN_GB=2; PARADA=999
source $H/biblioteca-metodos.sh
[ -x $VENV/bin/python ] || { python3 -m venv $VENV && $VENV/bin/pip install -q 'psycopg[binary]'; } || exit 1
PYDB=$VENV/bin/python
docker rm -f $CONT >/dev/null 2>&1
docker run -d --shm-size=2g --name $CONT -e PGHOST=/tmp -p 127.0.0.1:$PORTA:5432 $IMG bash -c "/usr/lib/postgresql/18/bin/initdb -D $DADOS -U postgres --auth=trust >/dev/null \
  && echo 'host all all all trust' >> $DADOS/pg_hba.conf && exec /usr/lib/postgresql/18/bin/postgres -D $DADOS -c listen_addresses='*' -c unix_socket_directories=/tmp -c wal_level=logical -c wal_compression=pglz \
  -c max_wal_size=512MB -c min_wal_size=160MB -c shared_buffers=256MB -c max_connections=50" >/dev/null || exit 1
for i in $(seq 1 60); do docker exec $CONT pg_isready -h /tmp >/dev/null 2>&1 && break; sleep 1; done
sqldb postgres "create role busca login" >/dev/null && sqldb postgres "create database busca owner busca" >/dev/null || exit 1
sqldb busca "grant all on schema public to busca" >/dev/null
echo "== extensões"; extensoes || { echo "FALHOU extensoes"; exit 1; }
echo "== esquema (as migrações V001 a V006 do indexador)"
for v in V001__candidato_doc V002__indice_hnsw V003__candidato_doc_reloptions V004__candidato_doc_vinculos V005__candidato_doc_embedding_512 V006__candidato_doc_validar_check; do
  { echo "set role busca;"; cat $MIGRACOES/$v.sql; } | px psql -U postgres -d busca -v ON_ERROR_STOP=1 >/dev/null || { echo "FALHOU $v"; exit 1; }
done
echo "== vetores e carga de $N linhas"
V=$A/vetores; mkdir -p $V; E2=$VETORES
head -c $((N*1024)) $E2/vetores-000.f16 > $V/vetores-000.f16; head -n $N $E2/ids-000.txt > $V/ids-000.txt
echo "{\"partes\":[{\"nome\":\"000\",\"linhas\":$N}],\"total\":$N}" > $V/MANIFESTO.json
python3 -I $H/ensaio_carga.py $E2 $N > $A/linhas.csv
docker exec -i -u postgres $CONT psql -U postgres -d busca -v ON_ERROR_STOP=1 -c "set role busca" \
  -c "\\copy candidato_doc (candidato_id, versao, texto, embedding_512, perfil_publico, tenants_vinculados, modelo, atualizado_em, removido, vinculos) from stdin with (format csv)" < $A/linhas.csv || { echo "FALHOU carga"; exit 1; }
echo "linhas: $(sqldb busca "select count(*) from candidato_doc")"
sqldb busca "set role busca; drop index if exists candidato_doc_embedding_512_hnsw" >/dev/null
px psql -U postgres -d busca -v ON_ERROR_STOP=1 -c "set role busca" -c "set maintenance_work_mem='512MB'" \
  -c "create index candidato_doc_embedding_512_hnsw on candidato_doc using hnsw (embedding_512 halfvec_cosine_ops) with (m = 24, ef_construction = 200)" -c "analyze candidato_doc" >/dev/null || exit 1
sqldb busca "select pg_size_pretty(pg_total_relation_size('candidato_doc')), pg_size_pretty(pg_relation_size('candidato_doc_embedding_512_hnsw'))"
echo "== sondas"; preparar_sondas $V $((N/10)) || { echo "FALHOU preparar_sondas"; exit 1; }
sqldb postgres "checkpoint" >/dev/null
tentar(){ "$@" || echo "FALHA REGISTRADA: $*"; }
echo "== hidratação plana"; $PYDB -I $H/hidratacao.py $PG busca plana $A/hidratacao-plana.json
N1=$((N/100)); [ $N1 -lt 25 ] && N1=25; N2=$((N/1000)); [ $N2 -lt 20 ] && N2=20
tentar celula r1-unico-1pct-repack busca repack $N1 0
SONDA_DEPOIS_LAPIDE=1 tentar celula v1-unico-1pct-vacuum busca vacuum $N1 0
tentar base_cifra
tentar chaves_sondas
$PYDB -I $H/hidratacao.py $PG a7_cifra cifra $A/hidratacao-cifra.json
tentar celula r2-cifra-1pct-repack a7_cifra repack $N1 1
tentar celula v2-cifra-1pct-vacuum a7_cifra vacuum $N1 1
tentar celula v4-unico-01pct-vacuum busca vacuum $N2 0
tentar base_part
tentar celula rp1-part-1pct a7_part repack-part $N1 0
echo; echo "=========== RESULTADO DO ENSAIO"
cat $A/celulas.jsonl | python3 -I -c '
import json,sys
for l in sys.stdin:
    d=json.loads(l); print({k:d[k] for k in ("rotulo","n","lapide_s","acao_s","wal_por_pessoa_bytes","decifraveis_antes","decifraveis_depois","vacuum_full_chaves_s")})'
echo "--- sondas (resto por classe; sondas_com_resto de 20; controles achados de 5)"
python3 -I -c '
import json,sys
for l in open(sys.argv[1]):
    d=json.loads(l); print(d["rotulo"], d["assinatura"], "resto", d["sondas_com_resto"], "/", d["de_sondas"], "controles", d["controles_achados"], "/", d["de_controles"])' $A/sondas.jsonl
echo "--- sentinelas"; for f in $A/sentinela-*.json; do python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(sys.argv[1].split("/")[-1], d["escritas"], d["max_s"], len(d["erros"]))' $f; done 2>/dev/null | head -12
echo "--- hidratação"; cat $A/hidratacao-*.json
docker rm -f $CONT >/dev/null
