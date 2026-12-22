#!/bin/bash
# As funções da série de métodos de limpeza em 5 milhões. Não roda sozinha: o `metodos-5m.sh` (máquina alugada)
# e o `ensaio-computador-comum.sh` (banco descartável) fazem `source` deste arquivo. Só contagens, tempos e bytes.
#
# Variáveis que o chamador define: A (pasta de trabalho), H (esta pasta), S3 (pasta do `sonda.py`; aqui, a mesma), PG (host do
# Postgres), MODO (vm | mac; `mac` quer dizer o computador comum do ensaio), e conforme o modo: K (vm: "sudo k3s kubectl -n orbit-experimento") ou CONT (mac: o contêiner
# com a imagem do pg-exp), DADOS (o PGDATA, no host na VM e dentro do contêiner no Mac), PARADA, TAXA_REAIS_H (1,70).
#
# O que cada célula faz (a régua está em `regua.md`): clona a base com CREATE DATABASE … STRATEGY file_copy (o resto de
# uma célula não contamina a seguinte), mede as sondas de bytes ANTES, pede o esquecimento (a lápide do indexador,
# mais a remoção das chaves no braço com cifra), roda a ação de limpeza (VACUUM ou pg_repack, e VACUUM FULL na `chaves`),
# mede a trava de escrita com uma sentinela (UPDATE a cada 200 ms numa linha de controle) e mede as sondas DEPOIS.
# Sondas: vetor (heap+TOAST, HNSW, pg_wal), texto (marca única de 32 caracteres, em claro só nos braços sem cifra) e chave
# (32 bytes, tabela `chaves`). O pg_wal é lido de duas formas: a JANELA (só o WAL gerado desde o pedido, cortado no LSN
# atual) e TUDO (todos os arquivos, como na série de resíduo físico, com o conteúdo velho dos segmentos reciclados).

MWM=${MWM:-18GB}; PYDB=${PYDB:-python3}; SONDA_DEPOIS_LAPIDE=${SONDA_DEPOIS_LAPIDE:-1}; CHAVES=${CHAVES:-0}; SENT_PID=""; DISCO_PID=""; TC=""
ts(){ python3 -c 'import time; print(f"{time.time():.3f}")'; }
dif(){ awk -v a="$1" -v b="$2" 'BEGIN{printf "%.1f", a - b}'; }
rodar_dados(){ if [ "$MODO" = mac ]; then docker exec "$CONT" sh -c "$1"; else sudo sh -c "$1"; fi; }
px(){ if [ "$MODO" = mac ]; then docker exec -i -u postgres "$CONT" "$@"; else $K exec -i pg-exp-1 -c postgres -- "$@"; fi; }
sqldb(){ px psql -U postgres -d "$1" -v ON_ERROR_STOP=1 -Atc "$2"; }
sql(){ sqldb "${DB:-busca}" "$1"; }
py(){ python3 -I "$H/sonda2.py" "$@"; }
agora(){ date -u +%FT%TZ; }
# custo M: confere o custo da VM ligada (e uma margem de M horas) contra a parada; no Mac não há custo
custo(){ [ "$MODO" = mac ] && return 0
  local h; h=$(awk '{printf "%.2f", $1/3600}' /proc/uptime)
  awk -v h=$h -v p=$PARADA -v m=${1:-0} -v t=${TAXA_REAIS_H:-1.70} 'BEGIN{r=h*t; printf "custo: %.2f h ligada, ~R$ %.2f\n", h, r; exit (r + m*t > p ? 1 : 0)}' \
    || { echo "PARADA: ~R\$ $PARADA de VM $(agora)"; exit 9; }; }
# segundos que restam até a parada, menos 0,5 h (teto de uma ação longa)
resta_s(){ [ "$MODO" = mac ] && { echo 7200; return; }; awk -v p=$PARADA -v t=${TAXA_REAIS_H:-1.70} '{s=(p/t)*3600 - $1 - 1800; print (s > 600 ? int(s) : 600)}' /proc/uptime; }
disco_livre_gb(){ rodar_dados "df -BG --output=avail $DADOS | tail -1" | tr -dc 0-9; }

# ---------------------------------------------------------------- arquivos e sondas
toast(){ sql "select coalesce(reltoastrelid::regclass::text, '') from pg_class where oid = 'candidato_doc'::regclass"; }
# os arquivos de uma relação (o principal e os segmentos .1, .2…), no host; o `; true` cobre o ls de um glob sem segmento
arquivos(){ local rel out; rel=$(sql "select pg_relation_filepath('$1')") && [ -n "$rel" ] || return 1
  out=$(rodar_dados "ls -d $DADOS/$rel $DADOS/$rel.[0-9]* 2>/dev/null; true")
  echo "$out" | grep -qx "$DADOS/$rel" || { echo "sem o arquivo de $1 em $DADOS/$rel" >&2; return 1; }
  echo $out; }  # numa linha só: o chamador monta `cat $fs` e uma quebra de linha viraria um comando por segmento (o HNSW de 5M tem 8 segmentos de 1 GB)
# os arquivos do heap e do TOAST de candidato_doc (numa tabela particionada, os de cada partição)
tabelas_heap(){ local k; k=$(sql "select relkind from pg_class where oid = 'candidato_doc'::regclass")
  if [ "$k" = p ]; then sql "select inhrelid::regclass::text from pg_inherits where inhparent = 'candidato_doc'::regclass order by 1"; else echo candidato_doc; fi; }
heap_arquivos(){ local t tt fs=""
  for t in $(tabelas_heap); do fs="$fs $(arquivos $t)" || return 1
    tt=$(sql "select coalesce(reltoastrelid::regclass::text, '') from pg_class where oid = '$t'::regclass"); [ -n "$tt" ] && { fs="$fs $(arquivos $tt)" || return 1; }; done
  echo $fs; }
# a janela do pg_wal: os bytes de WAL gerados desde INI (um LSN logo depois de um pg_switch_wal) até agora; o último
# segmento é cortado no deslocamento do LSN atual (depois dele há conteúdo velho de segmento reciclado)
wal_janela(){ local ini=$1 fim nf off ni lista f cmd=""
  fim=$(sql "select pg_current_wal_lsn()") || return 1
  IFS='|' read -r nf off < <(sql "select file_name, file_offset from pg_walfile_name_offset('$fim')")
  ni=$(sql "select pg_walfile_name('$ini')")
  lista=$(rodar_dados "ls $DADOS/pg_wal" | grep -E '^[0-9A-F]{24}$' | sort | awk -v a=$ni -v b=$nf '$0 >= a && $0 <= b')
  [ -n "$lista" ] || return 1
  for f in $lista; do if [ "$f" = "$nf" ]; then cmd="$cmd head -c $off $f;"; else cmd="$cmd cat $f;"; fi; done
  rodar_dados "cd $DADOS/pg_wal && { $cmd true; }" 2>/dev/null; }
wal_tudo(){ rodar_dados "cd $DADOS/pg_wal && for f in 0*; do cat \"\$f\" 2>/dev/null; done; true"; }
# sonda ROTULO MODO_DE_EXIGIR INI_LSN: MODO_DE_EXIGIR é "sem-cifra" (controles de vetor, hnsw e texto achados), "cifra"
# (controles de vetor, hnsw e chave achados) ou "nao". INI_LSN vazio pula a janela e o pg_wal inteiro.
marca_wal(){ local hex; hex=$(python3 -I -c 'import json,sys; print("".join(x["heap"] for x in json.load(open(sys.argv[1]))["controles"]))' $A/sondas.json) || return 1
  sqldb postgres "select pg_logical_emit_message(true, 'marca', decode('$hex', 'hex'))" >/dev/null; }
sonda(){ local r=$1 ex=$2 ini=${3:-} fs cheap="heap,texto" exh="" exn="" exc=""
  sql checkpoint >/dev/null || return 1
  case $ex in sem-cifra) exh="--exigir=heap,texto"; exn="--exigir";; cifra) exh="--exigir=heap"; exn="--exigir"; exc="--exigir";; esac
  fs=$(heap_arquivos) || return 1
  rodar_dados "cat $fs" | py procurar $A/sondas.json $cheap "$r-heap+toast" - $exh >> $A/sondas.jsonl || return 1
  fs=$(arquivos candidato_doc_embedding_512_hnsw 2>/dev/null) || fs=$(hnsw_arquivos) || return 1
  rodar_dados "cat $fs" | py procurar $A/sondas.json hnsw "$r-hnsw" - $exn >> $A/sondas.jsonl || return 1
  if [ "$ex" = cifra ] || [ "$CHAVES" = 1 ]; then
    fs=$(arquivos chaves) || return 1
    rodar_dados "cat $fs" | py procurar $A/sondas.json chave "$r-chaves" - $exc >> $A/sondas.jsonl || return 1
  fi
  if [ -n "$ini" ]; then
    local cl="heap,texto"; [ "$CHAVES" = 1 ] && cl="heap,texto,chave"
    marca_wal   # controle positivo: os controles de vetor escritos no WAL logo antes da leitura da janela provam o corte
    wal_janela "$ini" | py procurar $A/sondas.json $cl "$r-pg_wal-janela" - --exigir=heap >> $A/sondas.jsonl || return 1
  fi
  tail -6 $A/sondas.jsonl; }
# o HNSW de uma tabela particionada: um índice por partição (a sonda lê todos); numa tabela única, o índice nomeado
hnsw_arquivos(){ local i fs=""; for i in $(sql "select i.indexrelid::regclass::text from pg_index i join pg_class ic on ic.oid = i.indexrelid
    join pg_am a on a.oid = ic.relam where a.amname = 'hnsw' and ic.relkind = 'i' and (i.indrelid = 'candidato_doc'::regclass
    or i.indrelid in (select inhrelid from pg_inherits where inhparent = 'candidato_doc'::regclass)) order by 1"); do fs="$fs $(arquivos $i)" || return 1; done
  echo $fs; }

# ---------------------------------------------------------------- a lápide e as ações
# lapide ARQUIVO_DE_IDS N: o UPDATE do indexador (repositorio._LAPIDE), em lotes de 1.000; a contagem vem do
# "UPDATE n" do psql. Se existir candidatura_vinculo, apaga o vínculo antes (como o main do indexador). No braço com cifra,
# a lápide é a mesma: o texto_cifrado fica (a chave é que sai).
lapide(){ local ids=$1 n=$2
  python3 -I - "$ids" "$n" "$(sql "select to_regclass('candidatura_vinculo') is not null")" <<'PY' \
    | px psql -U postgres -d "${DB:-busca}" -v ON_ERROR_STOP=1 > $A/lapide-$ROT.log 2>&1 || return 1
import sys
ids = [l.strip() for l in open(sys.argv[1]) if l.strip()][:int(sys.argv[2])]
print("set role busca;")
for k in range(0, len(ids), 1000):
    lote = ",".join(f"'{i}'" for i in ids[k:k + 1000])
    if sys.argv[3] == "t":
        print(f"delete from candidatura_vinculo where candidato_id in ({lote});")
    print("update candidato_doc set versao = versao + 1, texto = NULL, embedding = NULL, embedding_512 = NULL,"
          " perfil_publico = false, tenants_vinculados = '{}', vinculos = '{}', modelo = NULL, atualizado_em = now(),"
          f" removido = true where candidato_id in ({lote}) and not removido;")
PY
  local c; c=$(awk '/^UPDATE/{s+=$2} END{print s+0}' $A/lapide-$ROT.log); echo "lápides: $c"; [ "$c" = "$n" ]; }
# apagar_chaves ARQUIVO_DE_IDS N: delete em `chaves` dos N esquecidos, em lotes de 1.000
apagar_chaves(){ local ids=$1 n=$2
  python3 -I - "$ids" "$n" <<'PY' | px psql -U postgres -d "${DB:-busca}" -v ON_ERROR_STOP=1 > $A/chaves-$ROT.log 2>&1 || return 1
import sys
ids = [l.strip() for l in open(sys.argv[1]) if l.strip()][:int(sys.argv[2])]
print("set role busca;")
for k in range(0, len(ids), 1000):
    print("delete from chaves where candidato_id in (%s);" % ",".join(f"'{i}'" for i in ids[k:k + 1000]))
PY
  local c; c=$(awk '/^DELETE/{s+=$2} END{print s+0}' $A/chaves-$ROT.log); echo "chaves apagadas: $c"; [ "$c" = "$n" ]; }
sonda_ids_sql(){ sed "s/.*/'&'/" $A/sondas.json.ids.sondas | paste -sd, -; }
# quantas das 20 sondas ainda decifram (a marca única volta do texto decifrado)
decifraveis(){ sql "select count(*) from candidato_doc d join chaves k using (candidato_id)
    where d.candidato_id in ($(sonda_ids_sql)) and d.texto_cifrado is not null
      and position((select marca from sondas_marca m where m.candidato_id = d.candidato_id) in
        convert_from(decrypt_iv(substr(d.texto_cifrado, 17), k.chave, substr(d.texto_cifrado, 1, 16), 'aes-cbc/pad:pkcs'), 'UTF8')) > 0"; }

# quantas das 20 sondas não têm mais linha em `chaves` (a prova da ausência da chave, não só um join vazio)
sem_chave(){ sql "select count(*) from (select unnest(array[$(sonda_ids_sql)]::uuid[]) as id) s where not exists (select 1 from chaves k where k.candidato_id = s.id)"; }
vacuum_acao(){ local s; s=$(resta_s)
  px psql -U postgres -d "$DB" -v ON_ERROR_STOP=1 -c "set role busca" -c "set maintenance_work_mem = '$MWM'" \
    -c "set statement_timeout = '${s}s'" -c '\timing on' -c "vacuum (verbose, index_cleanup on) candidato_doc" > $A/vacuum-$ROT.log 2>&1
  local rc=$?; grep -E 'Time:|index "|tuples:|canceling' $A/vacuum-$ROT.log | tail -6
  # a primeira linha "tuples:" é a do heap: tem de ter removido as lápides (>= N) e deixado só as da sentinela (a TOAST vem depois)
  local lin rem naorem; lin=$(grep -m1 'tuples:' $A/vacuum-$ROT.log)
  rem=$(echo "$lin" | sed -n 's/.*tuples: \([0-9]*\) removed.*/\1/p'); naorem=$(echo "$lin" | sed -n 's/.* \([0-9]*\) are dead but not yet removable.*/\1/p')
  echo "heap: $lin"
  [ "${rem:-0}" -ge $((n * 95 / 100)) ] && [ "${naorem:-999}" -le 100 ] || { echo "VACUUM não removeu as lápides do heap (>= 95% de $n) (removidas=${rem:-?} não removíveis=${naorem:-?})"; return 1; }
  return $rc; }
# repack_tabela TABELA: pg_repack como superusuário (o pod do CNPG usa o socket local), com a memória do índice e 3 trabalhadores
repack_tabela(){ px timeout "$(resta_s)" env PGOPTIONS="-c maintenance_work_mem=$MWM -c max_parallel_maintenance_workers=3 -c statement_timeout=0" \
    pg_repack -U postgres -d "$DB" -t "$1" --wait-timeout=120 >> $A/repack-$ROT.log 2>&1; }
repack_acao(){ local mb; mb=$(sql "select pg_total_relation_size('candidato_doc')/1048576")
  [ "$(disco_livre_gb)" -gt $((mb * 13 / 10 / 1024 + 8)) ] || { echo "SEM DISCO para o pg_repack: $(disco_livre_gb) GB livres, tabela $mb MB"; return 1; }
  repack_tabela candidato_doc; local rc=$?; tail -3 $A/repack-$ROT.log; return $rc; }
# repack_particionado: uma partição por vez; a sentinela de cada uma roda numa linha viva da própria partição
repack_particionado(){ local p cid rc=0 i=0
  for p in $(sql "select inhrelid::regclass::text from pg_inherits where inhparent = 'candidato_doc'::regclass order by 1"); do
    i=$((i+1)); cid=$(sql "select candidato_id from $p where not removido and candidato_id not in ($(sed "s/.*/'&'/" $A/sondas.json.alvos | paste -sd, -)) limit 1")
    sentinela_inicio "$ROT-p$i" "$cid"
    local t0 t1 r; t0=$(ts); repack_tabela $p; r=$?; t1=$(ts)
    sentinela_fim; printf '%s\t%s\t%s\t%s\n' "$ROT" "$p" "$(dif $t1 $t0)" "$r" >> $A/repack-particoes.tsv
    [ $r = 0 ] || rc=$r; done
  return $rc; }
vacuum_full_chaves(){ px psql -U postgres -d "$DB" -v ON_ERROR_STOP=1 -c "set role busca" -c "set maintenance_work_mem = '4GB'" -c '\timing on' \
    -c "vacuum (full) chaves" > $A/vacuum-chaves-$ROT.log 2>&1; local rc=$?; grep -E 'Time:' $A/vacuum-chaves-$ROT.log | tail -1; return $rc; }

# ---------------------------------------------------------------- sentinela e amostras
sentinela_inicio(){ SENT_ARQ=$A/sentinela-$1.json; [ -n "$2" ] || return 0
  $PYDB -I $H/sentinela.py $PG "$DB" "$2" $SENT_ARQ & SENT_PID=$!; sleep 1; }
sentinela_fim(){ [ -n "${SENT_PID:-}" ] || return 0; kill -TERM $SENT_PID 2>/dev/null; wait $SENT_PID 2>/dev/null; SENT_PID=""
  [ -s "$SENT_ARQ" ] && python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print("sentinela: escritas", d["escritas"], "max_s", d["max_s"], "erros", len(d["erros"]))' $SENT_ARQ; }
disco_inicio(){ DISCO_ARQ=$A/disco-$1.tsv; printf '%s\t%s\n' "$(agora)" "$(disco_livre_gb)" > $DISCO_ARQ
  (while sleep 20; do printf '%s\t%s\n' "$(agora)" "$(disco_livre_gb)" >> $DISCO_ARQ; done) & DISCO_PID=$!; }
disco_fim(){ kill $DISCO_PID 2>/dev/null; wait $DISCO_PID 2>/dev/null; printf '%s\t%s\n' "$(agora)" "$(disco_livre_gb)" >> $DISCO_ARQ; true; }
lsn(){ sql "select pg_current_wal_lsn()"; }
lsn_diff(){ sql "select pg_wal_lsn_diff('$2', '$1')::bigint"; }
# tam: tabela com índices | heap+TOAST | HNSW | chaves (MB); numa tabela particionada, a soma das partições
tam(){ sql "with t as (select oid from pg_class where oid = 'candidato_doc'::regclass and relkind <> 'p' union all
      select inhrelid from pg_inherits where inhparent = 'candidato_doc'::regclass)
    select (select coalesce(sum(pg_total_relation_size(oid)), 0) from t)::bigint / 1048576,
      (select coalesce(sum(pg_table_size(oid)), 0) from t)::bigint / 1048576,
      (select coalesce(sum(pg_relation_size(i.indexrelid)), 0) from pg_index i join pg_class ic on ic.oid = i.indexrelid join pg_am a on a.oid = ic.relam
        where a.amname = 'hnsw' and ic.relkind = 'i' and i.indrelid in (select oid from t))::bigint / 1048576,
      coalesce(pg_total_relation_size(to_regclass('chaves')), 0) / 1048576"; }

# ---------------------------------------------------------------- clonar e a célula
soltar_db(){ sqldb postgres "drop database if exists $1 with (force)" >/dev/null || echo "ATENÇÃO: não consegui apagar a base $1 ($(disco_livre_gb) GB livres)"; }
# clonar BASE NOVO: CHECKPOINT e CREATE DATABASE … STRATEGY file_copy (exige 0 conexões na base-modelo)
clonar(){ local base=$1 novo=$2 i
  [ "$(disco_livre_gb)" -gt "${DISCO_MIN_GB:-50}" ] || { echo "SEM DISCO para clonar: $(disco_livre_gb) GB livres"; return 1; }
  soltar_db $novo; local c0; c0=$(ts)
  for i in 1 2 3 4 5 6; do
    sqldb postgres "select pg_terminate_backend(pid) from pg_stat_activity where datname = '$base' and pid <> pg_backend_pid()" >/dev/null
    sqldb postgres "checkpoint" >/dev/null
    if px psql -U postgres -d postgres -v ON_ERROR_STOP=1 -c "create database $novo template $base owner busca strategy file_copy" 2>>$A/clones.log; then
      printf '%s\t%s\t%s\n' "$novo" "$base" "$(dif $(ts) $c0)" >> $A/clones.tsv; return 0; fi
    sleep 10; done
  echo "clone $base -> $novo falhou"; return 1; }
# celula ROTULO BASE METODO N CIFRA(0|1) [TEXTO_DO_ID_EM_SONDA]: uma linha em celulas.jsonl
#   METODO: vacuum | repack | repack-part
celula(){ local r=$1 base=$2 met=$3 n=$4 cifra=$5 db t0 t1 t2 t3 ini l0 l1 l2 tam0 tam1 dec0="" dec1="" ctl
  ROT=$r; db=c_$(echo "$r" | tr "A-Z-" "a-z_"); local DB=$db
  custo 0.4; echo "== célula $r ($base, $met, N=$n, cifra=$cifra) $(agora)"
  clonar $base $db || return 1
  sql "alter table candidato_doc set (autovacuum_enabled = false)" >/dev/null 2>&1 || true
  if [ "$met" = repack-part ]; then for p in $(sql "select inhrelid::regclass::text from pg_inherits where inhparent = 'candidato_doc'::regclass"); do
      sql "alter table $p set (autovacuum_enabled = false)" >/dev/null; done; fi
  [ "$cifra" = 1 ] && sql "alter table chaves set (autovacuum_enabled = false)" >/dev/null
  CHAVES=$cifra
  ctl=$(head -1 $A/sondas.json.sentinela)  # uma linha viva que não é sonda, esquecida nem controle
  tam0=$(tam | tr '|' ' ')
  local ex=sem-cifra; [ "$cifra" = 1 ] && ex=cifra
  sonda "$r-antes" $ex || { echo "sonda-antes falhou: as sondas não valem nesta célula"; soltar_db $db; return 1; }
  if [ "$cifra" = 1 ]; then dec0=$(decifraveis); [ "$dec0" = 20 ] || { echo "só $dec0 de 20 sondas decifram antes: a cifra não vale nesta célula"; soltar_db $db; return 1; }; fi
  # nenhum autovacuum de fora pode cair dentro da medição
  local w=0; while [ "$(sqldb postgres "select count(*) from pg_stat_activity where backend_type = 'autovacuum worker'")" != 0 ] && [ $w -lt 24 ]; do sleep 5; w=$((w+1)); done
  sql "select pg_switch_wal()" >/dev/null; ini=$(lsn); l0=$ini
  disco_inicio $r
  TC=""; t0=$(ts)
  local tk lk
  lapide $A/sondas.json.ids $n || { disco_fim; soltar_db $db; return 1; }
  tk=$(ts); lk=$(lsn)
  if [ "$cifra" = 1 ]; then apagar_chaves $A/sondas.json.ids $n || { disco_fim; soltar_db $db; return 1; }; fi
  t1=$(ts); l1=$(lsn)
  if [ "$SONDA_DEPOIS_LAPIDE" = 1 ]; then sonda "$r-depois-lapide" nao $ini; fi
  [ "$met" = repack-part ] || sentinela_inicio "$r" "$ctl"
  local t2a rc=0; t2a=$(ts)
  case $met in
    vacuum) vacuum_acao || rc=$?;;
    repack) repack_acao || rc=$?;;
    repack-part) repack_particionado || rc=$?;;
  esac
  [ "$cifra" = 1 ] && { local tc0; tc0=$(ts); vacuum_full_chaves || rc=$?; TC=$(dif $(ts) $tc0); }
  t2=$(ts); l2=$(lsn)
  [ "$met" = repack-part ] || sentinela_fim
  disco_fim
  [ $rc = 0 ] || { echo "ação $met falhou (rc=$rc) na célula $r"; soltar_db $db; return $rc; }
  local semch=""; if [ "$cifra" = 1 ]; then dec1=$(decifraveis); semch=$(sem_chave); echo "sondas sem linha em chaves: $semch de 20"; [ "$semch" = 20 ] || echo "ATENÇÃO: $semch de 20" >> $A/falhas.tsv; fi
  sonda "$r-depois-acao" $ex $ini || printf 'sonda-%s-depois-acao\t%s\tcontroles-nao-achados\n' "$r" "$(agora)" >> $A/falhas.tsv
  wal_tudo | py procurar $A/sondas.json $([ "$cifra" = 1 ] && echo heap,texto,chave || echo heap,texto) "$r-pg_wal-tudo" - >> $A/sondas.jsonl || true
  tam1=$(tam | tr '|' ' ')
  python3 -I - "$r" "$base" "$met" "$n" "$cifra" "$t0" "$t1" "$t2a" "$t2" "$(lsn_diff $l0 $l1)" "$(lsn_diff $l1 $l2)" "$tam0" "$tam1" "${dec0:-}" "${dec1:-}" "${TC:-}" "$(sort -n -k2 $A/disco-$r.tsv 2>/dev/null | head -1 | cut -f2)" "$(disco_livre_gb)" "$tk" "$(lsn_diff $l0 $lk)" "${semch:-}" <<'PY' >> $A/celulas.jsonl
import json, sys
a = sys.argv[1:]; f = lambda x: float(x) if x not in ("", None) else None
n = int(a[3]); wl, wa = int(a[9]), int(a[10])
print(json.dumps({"rotulo": a[0], "base": a[1], "metodo": a[2], "n": n, "cifra": a[4] == "1",
  "lapide_s": round(f(a[6]) - f(a[5]), 1), "acao_s": round(f(a[8]) - f(a[7]), 1), "pedido_ate_fim_s": round((f(a[6]) - f(a[5])) + (f(a[8]) - f(a[7])), 1),
  "wal_lapide_bytes": wl, "wal_acao_bytes": wa, "wal_por_pessoa_bytes": round((wl + wa) / n), "wal_por_pessoa_lapide_bytes": round(wl / n),
  "tamanho_mb_antes": a[11], "tamanho_mb_depois": a[12], "decifraveis_antes": a[13], "decifraveis_depois": a[14],
  "vacuum_full_chaves_s": f(a[15]), "lapide_so_s": round(f(a[18]) - f(a[5]), 1), "apagar_chaves_s": round(f(a[6]) - f(a[18]), 1),
  "wal_lapide_so_bytes": int(a[19]), "wal_apagar_chaves_bytes": wl - int(a[19]), "sondas_sem_linha_em_chaves": a[20], "disco_livre_min_gb": a[16], "disco_livre_fim_gb": a[17]}))
PY
  tail -1 $A/celulas.jsonl
  soltar_db $db
  echo "célula $r OK $(agora)"; }

# ---------------------------------------------------------------- bases derivadas (cifra e particionada)
# a lista dos índices e dos nomes que a tabela original tem, para recriar depois de trocar a tabela
defs_indices(){ sql "select string_agg(pg_get_indexdef(indexrelid), E';\n') || ';' from pg_index where indrelid = 'candidato_doc'::regclass and not indisprimary"; }
COLS="candidato_id, versao, texto, embedding, embedding_512, perfil_publico, tenants_vinculados, vinculos, modelo, atualizado_em, removido"
# base_cifra: a base `busca` clonada, o texto cifrado por candidato (AES-CBC do pgcrypto, uma chave de 32 bytes por pessoa,
# um IV de 16 bytes por linha, IV + texto cifrado em `texto_cifrado`), `texto` fica NULL e as chaves vão para `chaves`.
# Mede o custo de escrita numa amostra: a mesma amostra copiada em claro e cifrada.
base_cifra(){ local novo=a7_cifra defs; defs=$(DB=busca defs_indices) || return 1
  clonar busca $novo || return 1
  px psql -U postgres -d $novo -v ON_ERROR_STOP=1 > $A/base-cifra.log 2>&1 <<SQL
\timing on
create extension if not exists pgcrypto;
set role busca;
create table chaves (candidato_id uuid primary key, chave bytea not null) with (autovacuum_enabled = false);
\echo CHAVES
insert into chaves select candidato_id, gen_random_bytes(32) from candidato_doc;
-- a amostra: a mesma, em claro e cifrada (o custo relativo de escrita)
create temp table amostra as select candidato_id from candidato_doc tablesample bernoulli (10) limit 500000;
\echo AMOSTRA_CLARA
create unlogged table cx_clara as select d.candidato_id, d.texto from candidato_doc d join amostra using (candidato_id);
\echo AMOSTRA_CIFRADA
create unlogged table cx_cifrada as select x.candidato_id, x.iv || encrypt_iv(convert_to(x.texto, 'UTF8'), x.chave, x.iv, 'aes-cbc/pad:pkcs') as c
  from (select d.candidato_id, d.texto, k.chave, gen_random_bytes(16) as iv from candidato_doc d join amostra a using (candidato_id) join chaves k using (candidato_id) offset 0) x;
\echo AMOSTRA_FIM
select 'tam_amostra_clara_mb', pg_total_relation_size('cx_clara')/1048576, 'cifrada', pg_total_relation_size('cx_cifrada')/1048576;
drop table cx_clara, cx_cifrada;
\echo TABELA
create table candidato_doc_c (like candidato_doc including defaults) with (fillfactor = 80, autovacuum_enabled = false);
alter table candidato_doc_c add column texto_cifrado bytea;
insert into candidato_doc_c (candidato_id, versao, texto, embedding, embedding_512, perfil_publico, tenants_vinculados, vinculos, modelo, atualizado_em, removido, texto_cifrado)
  select x.candidato_id, x.versao, null, x.embedding, x.embedding_512, x.perfil_publico, x.tenants_vinculados, x.vinculos, x.modelo, x.atualizado_em, x.removido,
         x.iv || encrypt_iv(convert_to(x.texto, 'UTF8'), x.chave, x.iv, 'aes-cbc/pad:pkcs')
  from (select d.*, k.chave, gen_random_bytes(16) as iv from candidato_doc d join chaves k using (candidato_id) offset 0) x;
drop table candidato_doc;
alter table candidato_doc_c rename to candidato_doc;
alter table candidato_doc add constraint candidato_doc_pkey primary key (candidato_id);
create table sondas_marca (candidato_id uuid primary key, marca text not null);
\echo INDICES
set maintenance_work_mem = '$MWM'; set max_parallel_maintenance_workers = 3;
$defs
analyze candidato_doc;
analyze chaves;
SQL
  local rc=$?
  [ $rc = 0 ] || { soltar_db $novo; return 1; }
  # a marca de cada sonda (para a conferência de decifragem): vem do sondas.json, sem imprimir nada
  [ $rc = 0 ] && python3 -I - $A/sondas.json <<'PY' | px psql -U postgres -d $novo -v ON_ERROR_STOP=1 >/dev/null && return 0
import json, sys
s = json.load(open(sys.argv[1]))
print("set role busca;")
for x in s["sondas"]:
    if "texto" in x: print("insert into sondas_marca values ('%s', '%s') on conflict do nothing;" % (x["id"], bytes.fromhex(x["texto"]).decode()))
PY
  return 1; }
# base_part: a base `busca` clonada, `candidato_doc` com 32 partições por hash do candidato_id e um HNSW por partição
base_part(){ local novo=a7_part defs; defs=$(DB=busca defs_indices) || return 1
  clonar busca $novo || return 1
  px psql -U postgres -d $novo -v ON_ERROR_STOP=1 > $A/base-part.log 2>&1 <<SQL
\timing on
set role busca;
create table cd_p (like candidato_doc including defaults including constraints including storage) partition by hash (candidato_id);
do \$\$ begin for i in 0..31 loop
  execute format('create table cd_p_%s partition of cd_p for values with (modulus 32, remainder %s) with (fillfactor = 80, autovacuum_enabled = false)', lpad(i::text, 2, '0'), i);
end loop; end \$\$;
insert into cd_p select * from candidato_doc;
drop table candidato_doc;
alter table cd_p rename to candidato_doc;
alter table candidato_doc add constraint candidato_doc_pkey primary key (candidato_id);
\echo INDICES
set maintenance_work_mem = '$MWM'; set max_parallel_maintenance_workers = 3;
$defs
analyze candidato_doc;
select 'particoes', count(*) from pg_inherits where inhparent = 'candidato_doc'::regclass;
select 'hnsw_por_particao', count(*) from pg_index i join pg_am a on a.oid = (select relam from pg_class where oid = i.indexrelid)
  where a.amname = 'hnsw' and i.indrelid in (select inhrelid from pg_inherits where inhparent = 'candidato_doc'::regclass);
SQL
  return $?; }

# ---------------------------------------------------------------- as sondas
# preparar_sondas VETORES N: escolhe N esquecidos (os primeiros por sha256 do id), 20 sondas e 5 controles; acrescenta uma
# marca única de 32 caracteres ao texto das 25 linhas (armazenamento EXTERNAL, sem compressão) e grava as assinaturas de
# vetor (heap), de HNSW (l2_normalize do banco) e de texto. A chave entra depois (chaves_sondas), quando a base cifrada existe.
preparar_sondas(){ local vet=$1 n=$2 lista DB=busca
  py escolher $vet $n $A/sondas.json || return 1
  python3 -I - $A/sondas.json <<'PY' || return 1
import json, sys
a = sys.argv[1]; s = json.load(open(a))
open(a + ".ids.sondas", "w").write("\n".join(x["id"] for x in s["sondas"]) + "\n")
open(a + ".ids.controles", "w").write("\n".join(x["id"] for x in s["controles"]) + "\n")
PY
  lista=$(sed "s/.*/'&'/" $A/sondas.json.alvos | paste -sd, -)
  px psql -U postgres -d busca -v ON_ERROR_STOP=1 -c "set role busca" -c "alter table candidato_doc alter column texto set storage external" \
    -c "update candidato_doc set texto = texto || ' ' || md5(candidato_id::text || random()::text) where candidato_id in ($lista) and texto is not null" >/dev/null || return 1
  sql "select candidato_id::text || '|' || l2_normalize(embedding_512)::text from candidato_doc where candidato_id in ($lista)" | py normalizadas $A/sondas.json || return 1
  sql "select candidato_id::text || '|' || encode(convert_to(right(texto, 32), 'UTF8'), 'hex') || '|' from candidato_doc where candidato_id in ($lista)" | py extras $A/sondas.json || return 1
  python3 -I -c 'import json,sys; s=json.load(open(sys.argv[1])); x=s["sondas"]+s["controles"]; sys.exit(0 if all("heap" in i and "hnsw" in i and "texto" in i for i in x) and len(x)==25 else 1)' $A/sondas.json; }
chaves_sondas(){ local lista; lista=$(sed "s/.*/'&'/" $A/sondas.json.alvos | paste -sd, -)
  sqldb a7_cifra "select candidato_id::text || '||' || encode(chave, 'hex') from chaves where candidato_id in ($lista)" | py extras $A/sondas.json || return 1
  python3 -I -c 'import json,sys; s=json.load(open(sys.argv[1])); sys.exit(0 if all("chave" in i for i in s["sondas"]+s["controles"]) else 1)' $A/sondas.json; }
# tamanhos das bases (heap+TOAST e HNSW da tabela, e a base inteira), para o custo de tamanho da cifragem e do particionamento
tamanhos_bases(){ local b f=$A/tamanhos-bases.tsv; [ -s $f ] || printf 'base\tquando\tbase_mb\ttabela_total_mb\theap_toast_mb\thnsw_mb\tchaves_mb\n' > $f
  for b in "$@"; do printf '%s\t%s\t%s\t%s\n' "$b" "$(agora)" "$(sqldb postgres "select pg_database_size('$b')/1048576")" "$(DB=$b tam | tr '|' '\t')" >> $f; done; }

# ---------------------------------------------------------------- extensões e registro (falha cedo se faltar pg_repack)
extensoes(){ px psql -U postgres -d busca -v ON_ERROR_STOP=1 -c "create extension if not exists pg_repack" -c "create extension if not exists pgcrypto" \
    -c "create extension if not exists pg_buffercache" -c "create extension if not exists vector" >/dev/null && \
  sql "select 'server_version', current_setting('server_version') union all select 'extensao ' || extname, extversion from pg_extension union all
    select name, setting from pg_settings where name in ('wal_compression', 'full_page_writes', 'wal_level', 'max_wal_size', 'min_wal_size', 'wal_recycle',
      'checkpoint_timeout', 'shared_buffers', 'maintenance_work_mem', 'max_parallel_maintenance_workers', 'wal_segment_size')" | tee $A/registro.txt
  px pg_repack --version | tee -a $A/registro.txt
  rodar_dados "df -h $DADOS" | tee -a $A/registro.txt
  grep -q '^extensao pg_repack|' $A/registro.txt && grep -q '^extensao pgcrypto|' $A/registro.txt && grep -q '^extensao vector|' $A/registro.txt && grep -q 'pg_repack 1' $A/registro.txt; }

