"""Sondas de bytes do esquecimento (série de resíduo físico em 5 milhões): procuram a assinatura do vetor nos arquivos do Postgres.

  python3 -I sonda.py escolher VETORES_5M N SAIDA          # N esquecidos (os primeiros por sha256 do id), 20 sondas
                                                           # entre eles e 5 controles fora deles
  python3 -I sonda.py normalizadas SONDAS < linhas.txt     # grava a assinatura do HNSW (id|l2_normalize(v)::text)
  python3 -I sonda.py procurar SONDAS CLASSE ROTULO ARQ... # conta cada assinatura nos arquivos ("-" = stdin)

Duas assinaturas por candidato, 64 bytes do vetor de 512 em float16 little-endian (componentes 200 a 231):
  - heap: o vetor como o backfill gravou, lido do arquivo de vetores (é o halfvec do heap e do TOAST);
  - hnsw: o vetor normalizado, lido do banco: o halfvec_cosine_ops normaliza antes de gravar o elemento, e refazer a
    conta em Python erraria o arredondamento (achado da revisão feita por um agente com papel de administrador de banco de dados).
CLASSE diz qual assinatura usar. Um controle (não esquecido) tem de ser achado antes da lápide: senão a sonda não
vale, e `procurar --exigir-controles` sai com 3. Não imprime id nem dado pessoal: só contagens.
"""
import hashlib, json, struct, sys

def escolher(pasta, n, saida):
    m = json.load(open(f"{pasta}/MANIFESTO.json"))
    todos = []
    for p in m["partes"]:
        ids = [l.strip() for l in open(f"{pasta}/ids-{p['nome']}.txt")]
        todos += [(hashlib.sha256(i.encode()).hexdigest(), i, p["nome"], k) for k, i in enumerate(ids)]
    todos.sort()
    def assin(t):
        with open(f"{pasta}/vetores-{t[2]}.f16", "rb") as f:
            f.seek(t[3] * 1024 + 400); return f.read(64).hex()
    sondas = [{"id": t[1], "heap": assin(t)} for t in todos[:20]]
    controles = [{"id": t[1], "heap": assin(t)} for t in todos[-5:]]
    json.dump({"sondas": sondas, "controles": controles}, open(saida, "w"))
    open(saida + ".ids", "w").write("\n".join(t[1] for t in todos[:n]) + "\n")
    open(saida + ".alvos", "w").write("\n".join(x["id"] for x in sondas + controles) + "\n")
    print("esquecidos", n, "sondas", len(sondas), "controles", len(controles))

def normalizadas(arq):
    s = json.load(open(arq)); por = {}
    for l in sys.stdin:
        if "|" not in l: continue
        i, v = l.strip().split("|", 1)
        x = [float(c) for c in v.strip("[]").split(",")]
        por[i] = struct.pack("<512e", *x)[400:464].hex()
    for x in s["sondas"] + s["controles"]:
        x["hnsw"] = por[x["id"]]
    json.dump(s, open(arq, "w")); print("normalizadas", len(por))

def procurar(arq, classe, rotulo, arquivos, exigir):
    s = json.load(open(arq))
    pats = [("sonda", bytes.fromhex(x[classe])) for x in s["sondas"]] + \
           [("controle", bytes.fromhex(x[classe])) for x in s["controles"]]
    achados = [0] * len(pats); lidos = 0; ov = 63; CH = 64 << 20
    for a in arquivos:
        f = sys.stdin.buffer if a == "-" else open(a, "rb"); cauda = b""
        while True:
            b = f.read(CH)
            if not b: break
            buf = cauda + b; lidos += len(b)
            for i, (_, p) in enumerate(pats):
                achados[i] += buf.count(p)
            cauda = buf[-ov:]
    r = {"rotulo": rotulo, "assinatura": classe, "bytes_lidos": lidos,
         "sondas_com_resto": sum(1 for (c, _), n in zip(pats, achados) if c == "sonda" and n),
         "sondas_copias": sum(n for (c, _), n in zip(pats, achados) if c == "sonda"),
         "controles_achados": sum(1 for (c, _), n in zip(pats, achados) if c == "controle" and n),
         "de_sondas": len(s["sondas"]), "de_controles": len(s["controles"])}
    print(json.dumps(r))
    if exigir and (lidos == 0 or r["controles_achados"] < r["de_controles"]):
        print(f"CONTROLES FALHARAM em {rotulo}", file=sys.stderr); sys.exit(3)

if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if x != "--exigir-controles"]; ex = "--exigir-controles" in sys.argv
    if a[0] == "escolher": escolher(a[1], int(a[2]), a[3])
    elif a[0] == "normalizadas": normalizadas(a[1])
    elif a[0] == "procurar": procurar(a[1], a[2], a[3], a[4:], ex)
