"""Cria e carrega a tabela `doc` e constrói o índice (passo 3 do publico/README.md). Grava os tempos em segundos.

  python3 carga.py PASTA_DE_VETORES PORTA SAIDA_TEMPOS.json
"""
import hashlib, json, sys, time
import numpy as np, psycopg

pasta, porta, saida = sys.argv[1:4]
x = np.fromfile(f"{pasta}/vetores-000.f16", dtype="<f2").reshape(-1, 512)
ids = [l.strip() for l in open(f"{pasta}/ids-000.txt")]
t = [time.monotonic()]
with psycopg.connect(f"host=127.0.0.1 port={porta} user=postgres dbname=diag", autocommit=True) as c:
    c.execute("create extension if not exists vector")
    c.execute("create table doc (id text primary key, f boolean not null, v halfvec(512) not null)")
    with c.cursor().copy("copy doc (id, f, v) from stdin") as cp:
        for u, row in zip(ids, x):
            f = int(hashlib.sha256(u.encode()).hexdigest()[:8], 16) % 25 == 0
            cp.write_row((u, f, "[" + ",".join(f"{v:.6g}" for v in row) + "]"))
    t.append(time.monotonic())
    c.execute("set maintenance_work_mem = '2GB'")
    c.execute("create index doc_hnsw on doc using hnsw (v halfvec_cosine_ops) with (m = 24, ef_construction = 200)")
    t.append(time.monotonic())
    c.execute("vacuum analyze doc")
    t.append(time.monotonic())
with open(saida, "w") as f:
    json.dump({"carga_s": round(t[1] - t[0], 1), "indice_s": round(t[2] - t[1], 1),
               "vacuum_analyze_s": round(t[3] - t[2], 1)}, f)
