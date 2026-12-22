"""O custo de LEITURA da cifragem. p50 e p95 de chamadas que hidratam o texto de 200 candidatos
(a hidratação do resultado da busca), em claro (`plana`, a tabela `candidato_doc` com `texto`) ou decifrando (`cifra`,
`candidato_doc.texto_cifrado` + `chaves`, AES-CBC do pgcrypto). Roda na máquina de teste, uma conexão, chamadas em série: 100 de
aquecimento e 300 medidas, 200 ids sorteados (semente fixa) de uma lista de ids vivos.
Uso: python3 -I hidratacao.py HOST DB plana|cifra SAIDA   (senha pelo PGPASSFILE). Só latências em segundos."""
import json, random, statistics, sys, time
import psycopg
host, db, modo, saida = sys.argv[1:5]
assert modo in ("plana", "cifra")
c = psycopg.connect(host=host, user="busca", dbname=db, autocommit=True)
ids = [r[0] for r in c.execute("select candidato_id from candidato_doc tablesample system (0.2) where not removido limit 30000")]
if len(ids) < 2000:  # tabela pequena (ensaio num computador comum): o TABLESAMPLE pega poucos blocos
    ids = [r[0] for r in c.execute("select candidato_id from candidato_doc where not removido limit 30000")]
assert len(ids) >= 2000, f"poucos ids: {len(ids)}"
random.seed(7)
Q = {"plana": "select candidato_id, texto from candidato_doc where candidato_id = any(%s)",
     "cifra": "select d.candidato_id, convert_from(decrypt_iv(substr(d.texto_cifrado, 17), k.chave, substr(d.texto_cifrado, 1, 16), 'aes-cbc/pad:pkcs'), 'UTF8') "
              "from candidato_doc d join chaves k using (candidato_id) where d.candidato_id = any(%s)"}[modo]
def um():
    lote = random.sample(ids, 200); t = time.perf_counter()
    n = len(c.execute(Q, (lote,)).fetchall()); return time.perf_counter() - t, n
for _ in range(100): um()
res = [um() for _ in range(300)]
s = sorted(r[0] for r in res)
p = lambda q: s[min(len(s) - 1, int(q / 100 * len(s)))]
json.dump({"modo": modo, "base": db, "chamadas": len(s), "p50_s": round(p(50), 4), "p95_s": round(p(95), 4), "p99_s": round(p(99), 4),
           "media_s": round(statistics.mean(s), 4), "linhas_por_chamada_media": round(statistics.mean(r[1] for r in res), 1)}, open(saida, "w"))
print(json.dumps({"modo": modo, "p50_s": round(p(50), 4), "p95_s": round(p(95), 4)}))
