#!/bin/bash
# Série de métodos de limpeza em 5 milhões: esquecimento em escala e, na mesma máquina, uma matriz de custo da busca (que não faz
# parte deste artigo; os arquivos dela não estão no pacote, e essa etapa falha e é registrada em falhas.tsv sem derrubar o resto).
# Roda na máquina alugada, como ubuntu:
#   PG=… OS=… IX=… BU=… SD=… VINCULOS_E4=… PARADA=58 nohup bash metodos-5m.sh > ~/a7-escala-5m/tudo.log 2>&1 &
# A régua de cada item está em `regua.md`. Só dado sintético; nenhuma chave de API entra (a série não chama modelo).
#
# Ordem (a parada corta o fim, não o começo):
#   1. extensões (pg_repack, pgcrypto, pg_buffercache): falha cedo, antes de carregar 5M.
#   2. a base de 5M como na construção anterior (esquema, derivar, carga conferida contra os CSVs, migrar, backfill, vínculos, habilidades no
#      OpenSearch, HNSW m 24 ef_construction 200) e a sanidade da busca (a híbrida de uma célula tem de devolver itens).
#   3. A matriz de custo da busca em 5M: a matriz (3 modos × 4 células, 1 fria e 3 quentes) e o SQL ajustado. Não destroem nada.
#      Uma falha aqui fica em falhas.tsv e NÃO derruba o resto.
#   4. Esquecimento: sondas, e as 9 células, na ordem de `regua.md`. A cifrada e a particionada são construídas na hora de uso.
# Parada: PARADA reais de máquina ligada (padrão R$ 58), a R$ 1,70/h pelo /proc/uptime, antes de cada passo e de cada célula.
set -uo pipefail
: "${PG:?}" "${OS:?}" "${IX:?}" "${BU:?}" "${SD:?}" "${VINCULOS_E4:?}"
PARADA=${PARADA:-58}; N1=${N1:-50000}; MODO=vm; TAXA_REAIS_H=1.70
REPETICAO=${REPETICAO:-}  # vazia = rodada completa; sem o padrão, o `set -u` derrubava o roteiro no passo 3
A=~/a7-escala-5m; E=/var/lib/escala/entrada; H=$(cd "$(dirname "$0")" && pwd); S3=$H
mkdir -p $A; cd $A
K="sudo k3s kubectl -n orbit-experimento"
sec(){ $K get secret pg-exp-$1 -o jsonpath="{.data.$2}" | base64 -d; }
UC=$(sec candidatos username); UB=$(sec busca username)
export BUSCA_DB_URL="postgresql://$(sec busca username):$(sec busca password)@$PG:5432/busca"
export CANDIDATOS_DB_URL="postgresql://$(sec candidatos username):$(sec candidatos password)@$PG:5432/candidatos"
umask 077; printf '%s:5432:*:%s:%s\n' $PG "$(sec candidatos username)" "$(sec candidatos password)" > $A/.pgpass
printf '%s:5432:*:%s:%s\n' $PG "$(sec busca username)" "$(sec busca password)" >> $A/.pgpass
export PGPASSFILE=$A/.pgpass
trap 'rm -f $A/.pgpass' EXIT
export OPENSEARCH_URL=$OS OPENSEARCH_ALIAS=candidatos OPENSEARCH_INDICE=candidatos-v1
export OLLAMA_URL=http://127.0.0.1:11434 OLLAMA_MODELO=qwen3-embedding:0.6b OLLAMA_DIMENSOES=1024
export OIDC_ISSUER=https://idp.exemplo.test/realms/exemplo OIDC_JWKS_URI=http://127.0.0.1:1/certs OTEL_SDK_DISABLED=true UV_FROZEN=1
q(){ local u=$UC; [ "$1" = busca ] && u=$UB; psql -h $PG -U "$u" -d "$1" -Atc "$2"; }
PV=$($K get pvc pg-exp-1 -o jsonpath='{.spec.volumeName}'); DADOS=$(sudo sh -c "ls -d /var/lib/rancher/k3s/storage/${PV}*/pgdata" | head -1)
[ -n "$PV" ] && [ -n "$DADOS" ] || { echo "FIM COM FALHA sem PGDATA no host $(date -u +%FT%TZ)"; exit 1; }
# shellcheck source=biblioteca-metodos.sh
source $H/biblioteca-metodos.sh

mem(){ local f=$A/mem.tsv; [ -s $f ] || printf 'passo\tquando\tvm_usada_mb\tdisco_usado_gb\tcandidatos_db_mb\tbusca_db_mb\tcandidato_doc_mb\thnsw_mb\topensearch_mb\n' > $f
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$1" "$(agora)" "$(free -m | awk '/^Mem:/{print $3}')" \
    "$(df -BG --output=used / | tail -1 | tr -dc 0-9)" "$(q candidatos "select pg_database_size('candidatos')/1048576" 2>/dev/null)" \
    "$(q busca "select pg_database_size('busca')/1048576" 2>/dev/null)" "$(q busca "select pg_total_relation_size('candidato_doc')/1048576" 2>/dev/null)" \
    "$(q busca "select coalesce(pg_relation_size(to_regclass('candidato_doc_embedding_512_hnsw'))/1048576, 0)" 2>/dev/null)" \
    "$(curl -s "$OS/_cat/indices/candidatos-v1?bytes=b&h=store.size" | awk '{print int($1/1048576)}')" >> $f; }
# passo NOME FUNÇÃO…: se falha, o roteiro acaba (FIM COM FALHA). tentar NOME FUNÇÃO…: se falha, registra em falhas.tsv e segue.
registrar(){ printf '%s\t%s\t%s\t%s\n' "$1" "$(date -u -d @$2 +%FT%TZ)" "$(( $3 - $2 ))" "$4" >> $A/passos.tsv; echo "rc=$4 $1 $(( $3 - $2 ))s"; }
passo(){ local nome=$1; shift; local t0=$(date -u +%s); echo "== $nome $(agora)"; "$@"; local rc=$?; registrar "$nome" $t0 $(date -u +%s) $rc
  mem "$nome"; [ $rc = 0 ] || { echo "FIM COM FALHA $nome $(agora)"; exit $rc; }; custo; }
tentar(){ local nome=$1; shift; local t0=$(date -u +%s); echo "== $nome $(agora)"; "$@"; local rc=$?; registrar "$nome" $t0 $(date -u +%s) $rc
  mem "$nome"; [ $rc = 0 ] || { printf '%s\t%s\t%s\n' "$nome" "$(agora)" "$rc" >> $A/falhas.tsv; echo "FALHA REGISTRADA $nome: o roteiro segue"; }; custo; return 0; }

# ---------------------------------------------------------------- 1. registro e extensões
# ---------------------------------------------------------------- 2. a base de 5M (a da construção anterior, com a carga conferida contra os CSVs)
migrar(){ (cd $IX && uv run indexador migrar); }
backfill(){ local pasta=$1 n=$2 r=$3; (cd $IX && uv run indexador backfill --vetores $pasta --lote 500) > $A/backfill-$r.log 2>&1; local rc=$?
  grep -v 'opensearch POST' $A/backfill-$r.log | tail -2
  grep -q 'ignorados=0 falhas=0 fora_da_view=0 sem_vetor=0' $A/backfill-$r.log && [ $rc = 0 ] && \
  [ "$(q busca "select count(*) filter (where not removido and embedding_512 is null) from candidato_doc")" = 0 ] && \
  [ "$(q busca "select count(*) from candidato_doc where not removido")" = "$n" ]; }
vinculos(){ local ids=$1; (cd $BU && uv run python -I $VINCULOS_E4 aplicar --ids $ids --confirmo-orbit-experimento) 2>&1 | tail -2 &&
  { local c; c=$( (cd $BU && uv run python -I $VINCULOS_E4 conferir --ids $ids) 2>&1 | tail -1); echo "$c"; grep -q 'divergências: 0' <<<"$c"; }; }
# depois dos vínculos o índice do OpenSearch tem habilidades (sem elas o filtro obrigatório não acha ninguém: lição de uma execução anterior)
indice_com_habilidades(){ local n; n=$(curl -fsS "$OS/candidatos/_count" -H 'content-type: application/json' \
    -d '{"query":{"exists":{"field":"habilidades"}}}' | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["count"])')
  echo "documentos com habilidades: $n"; [ "${n:-0}" -gt 4500000 ]; }
indice(){ px psql -U postgres -d busca -v ON_ERROR_STOP=1 <<SQL
set role busca;
drop index if exists candidato_doc_embedding_512_hnsw;
set maintenance_work_mem = '18GB';
set max_parallel_maintenance_workers = 3;
\timing on
create index candidato_doc_embedding_512_hnsw on candidato_doc using hnsw (embedding_512 halfvec_cosine_ops) with (m = 24, ef_construction = 200);
\timing off
select 'indisvalid', indisvalid from pg_index where indexrelid = 'candidato_doc_embedding_512_hnsw'::regclass;
select 'tamanho', pg_relation_size('candidato_doc_embedding_512_hnsw'), pg_size_pretty(pg_relation_size('candidato_doc_embedding_512_hnsw'));
analyze candidato_doc;
SQL
}
esquema(){ px psql -U postgres -d candidatos -v ON_ERROR_STOP=1 -c "create extension if not exists vector" && \
  { pg_restore -h $PG -U $UC -d candidatos --no-owner --no-acl --schema-only $E/candidatos-1m.dump; true; } && \
  [ "$(q candidatos "select count(*) from indexador_candidato_v1")" = 0 ]; }
# 5M: as partes 000 a 004 dos vetores e o seed de 10M só com os ids delas (como na construção anterior). Os CSVs ficam em seed-5m/candidatos
# até o SQL ajustado ler (o item 6); contagens-5m.txt guarda as linhas de cada CSV para a carga conferir.
derivar5(){ local V=$A/vetores-5m; mkdir -p $V $A/seed-5m/candidatos && ln -sfn $E/seed-10m/vagas $A/seed-5m/vagas || return 1
  for p in 000 001 002 003 004; do for f in vetores-$p.f16 ids-$p.txt origem-$p.u8; do ln -sf $E/vetores-10m/$f $V/$f || return 1; done; done
  python3 -I - "$E" "$A" <<'PY' | tee $A/contagens-5m.txt || return 1
import csv, gzip, json, sys
E, A = sys.argv[1], sys.argv[2]
m = json.load(open(f"{E}/vetores-10m/MANIFESTO.json"))
m["partes"] = m["partes"][:5]; m["total"] = sum(p["linhas"] for p in m["partes"])
m["recorte"] = "série de métodos em 5M: partes 000 a 004 do vetores-10m, como na construção anterior"
json.dump(m, open(f"{A}/vetores-5m/MANIFESTO.json", "w"), indent=1)
ids = set()
for p in ("000", "001", "002", "003", "004"):
    ids.update(l.strip() for l in open(f"{E}/vetores-10m/ids-{p}.txt") if l.strip())
csv.field_size_limit(1 << 30)
for nome, chave in (("candidato", "id"), ("experiencia", "candidato_id"), ("habilidade_candidato", "candidato_id")):
    with gzip.open(f"{E}/seed-10m/candidatos/{nome}.csv.gz", "rt", encoding="utf-8", newline="") as ent, \
         open(f"{A}/seed-5m/candidatos/{nome}.csv", "w", encoding="utf-8", newline="") as sai:
        r = csv.DictReader(ent); w = csv.DictWriter(sai, fieldnames=r.fieldnames, lineterminator="\n"); w.writeheader()
        n = 0
        for linha in r:
            if linha[chave] in ids:
                w.writerow(linha); n += 1
    print(nome, n)
print("ids", len(ids), "total", m["total"])
PY
  [ "$(awk 'END{print NR}' $V/ids-00{0,1,2,3,4}.txt)" = 5000000 ] && \
  python3 -I $VINCULOS_E4 listar --seed $A/seed-5m --vagas $E/e4-5m/vagas_e4.txt --saida $A/vinculos-5m; }
# carga: a view, a experiência e as habilidades têm de bater com as linhas dos CSVs (uma execução anterior só conferia a view)
carga(){ (cd $SD && PGHOST=$PG PGPORT=5432 PGDATABASE=candidatos PGUSER=$UC uv run seed carga --dados $A/seed-5m) 2>&1 | tail -6
  local rc=${PIPESTATUS[0]} v ex hb ec ee eh
  v=$(q candidatos "select count(*) from indexador_candidato_v1"); ex=$(q candidatos "select count(*) from experiencia")
  hb=$(q candidatos "select count(*) from habilidade_candidato")
  ec=$(awk '$1=="candidato"{print $2}' $A/contagens-5m.txt); ee=$(awk '$1=="experiencia"{print $2}' $A/contagens-5m.txt); eh=$(awk '$1=="habilidade_candidato"{print $2}' $A/contagens-5m.txt)
  echo "view=$v experiencia=$ex habilidade=$hb esperado=$ec $ee $eh"; [ $rc = 0 ] && [ "$v" = 5000000 ] && [ "$v" = "$ec" ] && [ "$ex" = "$ee" ] && [ "$hb" = "$eh" ]; }

# ---------------------------------------------------------------- 3. matriz de custo da busca em 5M
# o python do ambiente do `busca` (psycopg), sem o `uv run` por cima: a sentinela precisa de SIGTERM direto
pydb_ok(){ PYDB=$BU/.venv/bin/python; [ -x $PYDB ] && $PYDB -I -c 'import psycopg; print("psycopg", psycopg.__version__)'; }
# reiniciar MODO: o que o modo toca (palavra_chave: OpenSearch; semantica: Postgres; hibrida: os dois) e o cache de página
esperar_pod(){ local pod=$1 i; for i in $(seq 1 120); do [ "$($K get pod $pod -o jsonpath='{.status.containerStatuses[0].ready}' 2>/dev/null)" = true ] && return 0; sleep 5; done; return 1; }
reiniciar(){ local modo=$1
  case $modo in palavra_chave|hibrida) $K delete pod os-exp-0 --wait=true >/dev/null && esperar_pod os-exp-0 || return 1
    curl -fsS "$OS/_cluster/health?wait_for_status=yellow&timeout=120s" >/dev/null || return 1;; esac
  case $modo in semantica|hibrida) $K delete pod pg-exp-1 --wait=true >/dev/null && esperar_pod pg-exp-1 || return 1
    for i in $(seq 1 60); do sql "select 1" >/dev/null 2>&1 && break; sleep 5; done;; esac
  sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null; }
ram_depois(){ local r=$1 bc pg os hp
  bc=$(sqldb busca "select coalesce(string_agg(relname || '=' || mb, ',' order by mb desc), '') from (select c.relname, (count(*) * 8 / 1024)::int mb
      from pg_buffercache b join pg_class c on b.relfilenode = pg_relation_filenode(c.oid)
      where b.reldatabase = (select oid from pg_database where datname = 'busca') group by 1 order by 2 desc limit 6) x" 2>/dev/null)
  pg=$($K exec pg-exp-1 -c postgres -- cat /sys/fs/cgroup/memory.peak 2>/dev/null); os=$($K exec os-exp-0 -- cat /sys/fs/cgroup/memory.peak 2>/dev/null)
  hp=$(curl -s "$OS/_nodes/stats/jvm" | python3 -I -c 'import json,sys; d=json.load(sys.stdin)["nodes"]; print(sum(n["jvm"]["mem"]["heap_used_in_bytes"] for n in d.values()))' 2>/dev/null)
  [ -s $A/ram.tsv ] || printf 'rotulo\tquando\tpg_pico_bytes\tos_pico_bytes\tos_heap_usado_bytes\tpg_buffercache_mb_por_relacao\n' > $A/ram.tsv
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$r" "$(agora)" "$pg" "$os" "$hp" "$bc" >> $A/ram.tsv; }
MATRIZ="--dados $A/seed-5m --mapa $A/vinculos-5m/mapa.json --listas $E/e4-10m/listas.json --vetores $E/e4-1m/vetores-consulta.json"
sanidade_busca(){ local f=$A/sanidade-hibrida.json
  (cd $BU && BUSCA_EF_SEARCH=100 uv run python -I $H/matriz_busca.py medir $MATRIZ --modo hibrida --celula grande/muito --saida $f --rodadas 1 --sem-fria) > $A/sanidade.log 2>&1 \
    || { tail -5 $A/sanidade.log; return 1; }
  python3 -I -c 'import json,sys; q=json.load(open(sys.argv[1]))["quentes"][0]; print("itens_medios", q["itens_medios"], "erros", q["erros"]); sys.exit(0 if q["itens_medios"] >= 1 and not q["erros"] else 1)' $f \
    && touch $A/sanidade.ok; }
matriz_5m(){ local modo cel cels f rc=0
  cels=$(cd $BU && BUSCA_EF_SEARCH=100 uv run python -I $H/matriz_busca.py listar --dados $A/seed-5m --mapa $A/vinculos-5m/mapa.json --listas $E/e4-10m/listas.json) || return 1
  echo "células: $(echo $cels)"
  for modo in palavra_chave semantica hibrida; do for cel in $cels; do
    custo 0.2
    reiniciar $modo || { echo "reiniciar $modo falhou"; return 1; }
    f=$A/matriz-5m-$modo-$(echo $cel | tr / -).json
    (cd $BU && BUSCA_EF_SEARCH=100 uv run python -I $H/matriz_busca.py medir $MATRIZ --modo $modo --celula $cel --saida $f) >> $A/matriz-5m.log 2>&1 \
      && tail -1 $A/matriz-5m.log || { echo "FALHOU $modo $cel"; rc=1; }
    ram_depois "5m-$modo-$(echo $cel | tr / -)"
  done; done; return $rc; }
sql_5m(){ (cd $BU && uv run python -I $H/sql_variantes.py 5m $A/seed-5m/candidatos $E/params.json $A/a1sql-5m) > $A/a1sql-5m.log 2>&1; local rc=$?; tail -5 $A/a1sql-5m.log
  sqldb busca "drop schema if exists a1sql cascade" >/dev/null
  local f; for f in $A/a1sql-5m/*; do [ -f "$f" ] && cp "$f" "$A/a1sql-5m-$(basename "$f")"; done; return $rc; }

# ---------------------------------------------------------------- 4. esquecimento
# a base única: depois da matriz (sem o schema a1sql nem o CSV) e antes de clonar; conexões fechadas
base_unica_pronta(){ sqldb busca "drop schema if exists a1sql cascade" >/dev/null; rm -rf $A/seed-5m/candidatos
  sqldb busca "vacuum analyze candidato_doc" >/dev/null && sqldb postgres "checkpoint" >/dev/null; }
garantir(){ [ "$(sqldb postgres "select count(*) from pg_database where datname = '$1'")" = 1 ]; }
celula_se(){ local base=$1; shift; if garantir $base; then tentar celula-$1 celula "$@"; else echo "sem a base $base: célula $1 não roda"; printf 'celula-%s\t%s\tsem-base\n' "$1" "$(agora)" >> $A/falhas.tsv; fi; }

tudo(){
  passo 5m-extensoes extensoes
  passo 5m-esquema esquema
  passo 5m-derivar derivar5
  passo 5m-carga carga
  passo 5m-migrar migrar
  passo 5m-backfill backfill $A/vetores-5m 5000000 5m
  passo 5m-vinculos vinculos $A/vinculos-5m
  passo 5m-habilidades indice_com_habilidades
  passo 5m-indice indice
  # a sanidade da busca (a híbrida de uma célula devolve itens) decide só a matriz: sem ela a matriz seria lixo, mas o esquecimento não
  # depende do serviço de busca e segue
  tentar 5m-sanidade-busca sanidade_busca
  passo 5m-pydb pydb_ok
  # REPETICAO=1 (uma segunda máquina, só para as células únicas e cifra que falharam na primeira): sem a matriz e sem a base particionada
  if [ -n "$REPETICAO" ]; then echo "REPETICAO: sem a matriz e sem as células particionadas (valem as da primeira máquina)"
  elif [ -f $A/sanidade.ok ]; then tentar a1-matriz-5m matriz_5m; else echo "MATRIZ NÃO RODA: sanidade da busca falhou"; printf 'a1-matriz-5m\t%s\tsem-sanidade\n' "$(agora)" >> $A/falhas.tsv; fi
  [ -n "$REPETICAO" ] || tentar a1-sql-5m sql_5m
  passo a7-base-unica base_unica_pronta
  passo a7-sondas preparar_sondas $A/vetores-5m $N1
  tentar hidratacao-plana $PYDB -I $H/hidratacao.py $PG busca plana $A/hidratacao-plana.json
  tentar tamanhos-busca tamanhos_bases busca
  # (1) pg_repack, único, 1%, sem cifra
  celula_se busca r1-unico-1pct-repack busca repack $N1 0
  # (2) VACUUM, único, 1%, sem cifra (com a sonda depois da lápide, como na série de resíduo físico)
  SONDA_DEPOIS_LAPIDE=1 celula_se busca v1-unico-1pct-vacuum busca vacuum $N1 0
  # (3) e (4): com cifra
  tentar base-cifra base_cifra
  tentar chaves-sondas chaves_sondas
  tentar hidratacao-cifra $PYDB -I $H/hidratacao.py $PG a7_cifra cifra $A/hidratacao-cifra.json
  tentar tamanhos-cifra tamanhos_bases a7_cifra
  celula_se a7_cifra r2-cifra-1pct-repack a7_cifra repack $N1 1
  celula_se a7_cifra v2-cifra-1pct-vacuum a7_cifra vacuum $N1 1
  sqldb postgres "drop database if exists a7_cifra" >/dev/null
  # (5) a (7): o volume, na tabela única
  celula_se busca v3-unico-001pct-vacuum busca vacuum 500 0
  celula_se busca v4-unico-01pct-vacuum busca vacuum 5000 0
  celula_se busca r3-unico-001pct-repack busca repack 500 0
  # (8) e (9): o índice particionado
  if [ -z "$REPETICAO" ]; then
  tentar base-part base_part
  tentar tamanhos-part tamanhos_bases a7_part
  celula_se a7_part rp1-part-1pct a7_part repack-part $N1 0
  celula_se a7_part rp2-part-01pct a7_part repack-part 5000 0
  sqldb postgres "drop database if exists a7_part" >/dev/null
  fi
  custo
  if [ -s $A/falhas.tsv ]; then echo "FIM COM FALHA parcial: $(wc -l < $A/falhas.tsv) peça(s) em falhas.tsv $(agora)"; else echo "FIM OK $(agora)"; fi; }
tudo
