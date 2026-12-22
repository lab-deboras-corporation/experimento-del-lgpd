"""A escrita de sentinela, durante a ação de limpeza (VACUUM, pg_repack). A cada 200 ms, em UMA linha viva
que não é sonda nem esquecida, dois UPDATEs: um HOT (`atualizado_em`) e um que alterna `embedding_512` entre dois vetores
(não é HOT: insere no HNSW e na pkey, que é a escrita do produto). A maior latência é a trava de escrita (régua: <= 60 s);
uma trava que estoura o statement_timeout entra com a duração. Termina no SIGTERM e grava o resumo em SAIDA. Só números.
Uso: python3 -I sentinela.py HOST DB ID_DA_LINHA SAIDA   (a senha vem do PGPASSFILE)."""
import json, signal, sys, time
import psycopg
host, db, cid, saida = sys.argv[1:5]
parar = False
def _fim(*_):
    global parar; parar = True
signal.signal(signal.SIGTERM, _fim); signal.signal(signal.SIGINT, _fim)
lat, latv, erros, lentas = [], [], [], []
t0 = time.time(); c = None; v = [None, None]; k = 0
def resumo(s):
    s = sorted(s); return {"n": len(s), "max_s": round(s[-1], 3) if s else None, "p99_s": round(s[int(0.99 * (len(s) - 1))], 3) if s else None}
while not parar:
    t = time.perf_counter()
    try:
        if c is None:
            c = psycopg.connect(host=host, user="busca", dbname=db, autocommit=True, connect_timeout=10, options="-c statement_timeout=120000")
            if v[0] is None:
                a = c.execute("select embedding_512::text from candidato_doc where candidato_id = %s", (cid,)).fetchone()[0]
                x = [float(i) for i in a.strip("[]").split(",")]; x[0] = x[0] + 0.001
                v = [a, "[" + ",".join(repr(i) for i in x) + "]"]
        t = time.perf_counter()
        c.execute("update candidato_doc set atualizado_em = now() where candidato_id = %s", (cid,))
        d = time.perf_counter() - t; lat.append(d)
        t = time.perf_counter(); k += 1
        c.execute("update candidato_doc set embedding_512 = %s::halfvec where candidato_id = %s", (v[k % 2], cid))
        dv = time.perf_counter() - t; latv.append(dv)
        for nome, x in (("hot", d), ("vetor", dv)):
            if x > 1.0: lentas.append({"em_s": round(time.time() - t0, 1), "tipo": nome, "latencia_s": round(x, 2)})
    except Exception as e:
        dur = time.perf_counter() - t
        erros.append({"em_s": round(time.time() - t0, 1), "tipo": type(e).__name__, "duracao_s": round(dur, 2)}); lat.append(dur)
        try: c.close()
        except Exception: pass
        c = None
    time.sleep(0.2)
r = resumo(lat); rv = resumo(latv)
json.dump({"escritas": r["n"], "max_s": r["max_s"], "p99_s": r["p99_s"], "vetor_escritas": rv["n"], "vetor_max_s": rv["max_s"], "vetor_p99_s": rv["p99_s"],
           "acima_de_1s": lentas[:50], "erros": erros[:50], "duracao_s": round(time.time() - t0, 1)}, open(saida, "w"))
