"""Sondas de bytes com várias assinaturas numa leitura só (série de métodos de limpeza em 5 milhões). Estende o `sonda.py`.

  python3 -I sonda2.py escolher VETORES_5M N SAIDA            # como no `sonda.py`: N esquecidos (primeiros por sha256 do id),
                                                              # 20 sondas entre eles, 5 controles fora; grava SAIDA.ids,
                                                              # SAIDA.alvos (os 25 ids) e a assinatura "heap" (vetor)
  python3 -I sonda2.py normalizadas SONDAS < id|vetor         # a assinatura "hnsw" (l2_normalize do banco)
  python3 -I sonda2.py extras SONDAS < id|texto_hex|chave_hex # as assinaturas "texto" (marca única) e "chave" (32 bytes)
  python3 -I sonda2.py procurar SONDAS CLASSES ROTULO [--exigir] ARQ...
        # CLASSES: lista separada por vírgula (heap,texto,chave,hnsw). Uma leitura dos arquivos ("-" = stdin), uma linha
        # JSON por classe. --exigir[=c1,c2]: a rodada para (código 3) se algum controle das classes (padrão: todas) não for
        # achado; uma classe sem controle também falha.

Só contagens: nenhum id nem dado pessoal é impresso. O que cada classe é: heap = 64 bytes do halfvec de 512 como o
backfill gravou; hnsw = o vetor normalizado como o HNSW o grava; texto = a marca única (32 hex = 32 bytes) que o roteiro
acrescenta ao texto das 25 linhas, para a assinatura ser só delas; chave = a chave de 32 bytes da pessoa em `chaves`.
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
    open(saida + ".sentinela", "w").write(todos[-6][1] + "\n")  # uma linha viva fora das sondas e dos esquecidos (N <= 5M - 6)
    open(saida + ".alvos", "w").write("\n".join(x["id"] for x in sondas + controles) + "\n")
    print("esquecidos", n, "sondas", len(sondas), "controles", len(controles))

def _gravar(arq, campo, linhas, tam_hex):
    s = json.load(open(arq)); n = 0
    for x in s["sondas"] + s["controles"]:
        v = linhas.get(x["id"])
        if v:
            assert len(v) == tam_hex, f"assinatura {campo} com {len(v)} hex"
            x[campo] = v; n += 1
    json.dump(s, open(arq, "w")); print(campo, n)

def normalizadas(arq):
    por = {}
    for l in sys.stdin:
        if "|" not in l: continue
        i, v = l.strip().split("|", 1)
        x = [float(c) for c in v.strip("[]").split(",")]
        por[i] = struct.pack("<512e", *x)[400:464].hex()
    _gravar(arq, "hnsw", por, 128)

def extras(arq):
    tx, ch = {}, {}
    for l in sys.stdin:
        p = l.rstrip("\n").split("|")
        if len(p) != 3: continue
        if p[1]: tx[p[0]] = p[1]
        if p[2]: ch[p[0]] = p[2]
    _gravar(arq, "texto", tx, 64); _gravar(arq, "chave", ch, 64)

def procurar(arq, classes, rotulo, arquivos, exigir):
    # exigir: None (não exige), True (todas as classes) ou lista de classes
    s = json.load(open(arq)); classes = classes.split(",")
    pats = []  # (classe, tipo, bytes)
    for c in classes:
        for x in s["sondas"]:
            if c in x: pats.append((c, "sonda", bytes.fromhex(x[c])))
        for x in s["controles"]:
            if c in x: pats.append((c, "controle", bytes.fromhex(x[c])))
    achados = [0] * len(pats); lidos = 0; ov = 63; CH = 64 << 20
    for a in arquivos:
        f = sys.stdin.buffer if a == "-" else open(a, "rb"); cauda = b""
        while True:
            b = f.read(CH)
            if not b: break
            buf = cauda + b; lidos += len(b)
            for i, (_, _, p) in enumerate(pats):
                achados[i] += buf.count(p)
            cauda = buf[-ov:]
    falhou = False
    for c in classes:
        idx = [i for i, p in enumerate(pats) if p[0] == c]
        sd = [i for i in idx if pats[i][1] == "sonda"]; ct = [i for i in idx if pats[i][1] == "controle"]
        r = {"rotulo": rotulo, "assinatura": c, "bytes_lidos": lidos,
             "sondas_com_resto": sum(1 for i in sd if achados[i]), "sondas_copias": sum(achados[i] for i in sd),
             "controles_achados": sum(1 for i in ct if achados[i]), "de_sondas": len(sd), "de_controles": len(ct)}
        print(json.dumps(r))
        if exigir and (exigir is True or c in exigir) and (lidos == 0 or r["controles_achados"] < r["de_controles"] or not ct):
            print(f"CONTROLES FALHARAM em {rotulo} ({c})", file=sys.stderr); falhou = True
    if falhou: sys.exit(3)

if __name__ == "__main__":
    ex = None; a = []
    for x in sys.argv[1:]:
        if x == "--exigir": ex = True
        elif x.startswith("--exigir="): ex = x.split("=", 1)[1].split(",")
        else: a.append(x)
    if a[0] == "escolher": escolher(a[1], int(a[2]), a[3])
    elif a[0] == "normalizadas": normalizadas(a[1])
    elif a[0] == "extras": extras(a[1])
    elif a[0] == "procurar": procurar(a[1], a[2], a[3], a[4:], ex)
