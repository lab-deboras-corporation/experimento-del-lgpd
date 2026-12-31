"""Aplica a tabela "Como se decide" da régua da fase 3 às execuções válidas. Escrito e enviado antes da rodada.

  python3 veredito.py PASTA     # PASTA/S31, PASTA/C31, PASTA/F31, ..., cada uma com conferencia.json

Com execução faltando, uma hipótese não sai confirmada: sai descartada, se as válidas já bastam, ou inconclusiva.
"""
import json, os, sys

CELULAS, SEMENTES, LINHAS = "SCF", range(31, 36), 100_000

def carregar(pasta, sementes=SEMENTES, linhas=LINHAS):
    ex, entradas = {}, {}
    for s in sementes:
        for c in CELULAS:
            p = os.path.join(pasta, f"{c}{s}", "conferencia.json")
            if not os.path.exists(p): continue
            x = json.load(open(p))
            if x["situacao"] != "vale" or (x["celula"], x["semente"], x["linhas"]) != (c, s, linhas): continue
            if entradas.setdefault(s, x["entrada_sha256"]) != x["entrada_sha256"]: sys.exit(f"{c}{s}: dados diferentes dos das outras células na mesma semente")
            ex[c, s] = x
    return ex

def ver(x, n, lado, parte): return set(x["sondas"][str(n)][lado][parte])

# cada pergunta dá, por execução: (cumpre a coluna "Confirmada", conta para a "Descartada", o que publicar)
def h1(c, x):
    so_na_replica = {f"{n} {p}": sorted(ver(x, n, "replica", p) - ver(x, n, "primario", p)) for n in (3, 4) for p in ("tabela", "indice")}
    violou = any(so_na_replica.values())
    return not violou, violou, {"so_na_replica": {k: v for k, v in so_na_replica.items() if v}, "resto_no_primario": {n: len(ver(x, n, "primario", "tabela") | ver(x, n, "primario", "indice")) for n in (3, 4)}}
def lados(x, n, parte): return {"primario": len(ver(x, n, "primario", parte)), "replica": len(ver(x, n, "replica", parte))}
def h2(c, x):
    p, r = ver(x, 3, "primario", "tabela"), ver(x, 3, "replica", "tabela")
    return p == r and len(p) > 0, p != r, lados(x, 3, "tabela") | {"mesmo_conjunto": p == r, "mesmas_posicoes": x["mesmas_posicoes_na_tabela"].get("3")}
def h3(c, x):
    t = lados(x, 3, "tabela"); return t["replica"] == 0 < t["primario"], t["replica"] > 0, t
def h4(c, x):
    t, i = lados(x, 2, "tabela"), lados(x, 2, "indice"); cheia = t["replica"] == i["replica"] == 20
    return cheia and i["primario"] == 0 and (c != "F" or t["primario"] == 0), not cheia, {"tabela": t, "indice": i}

PERGUNTAS = {"H1, réplica em dia": (h1, "SCF", 1), "H2, sem checkpoint": (h2, "S", 3), "H3, com checkpoint no meio": (h3, "C", 3), "H4, réplica atrasada": (h4, "SCF", 3)}

def decidir(ex):
    r = {"execucoes_validas": len(ex)}
    for nome, (f, celulas, bastam) in PERGUNTAS.items():
        pedidas = [(c, s) for s in SEMENTES for c in celulas]; contas = {k: f(k[0], ex[k]) for k in pedidas if k in ex}
        contra = sum(x[1] for x in contas.values())
        leitura = "descartada" if contra >= bastam else "confirmada" if len(contas) == len(pedidas) and all(x[0] for x in contas.values()) else "inconclusiva"
        r[nome] = {"leitura": leitura, "falta": [f"{c}{s}" for c, s in pedidas if (c, s) not in ex], "conta": {f"{c}{s}": x[2] for (c, s), x in contas.items()}}
    r["sonda_so_no_primario"] = {f"{c}{s}": d for (c, s), x in ex.items() if (d := {n: len(ver(x, n, "primario", "tabela") - ver(x, n, "replica", "tabela")) for n in (3, 4)}) and any(d.values())}
    return r

if __name__ == "__main__": print(json.dumps(decidir(carregar(sys.argv[1])), ensure_ascii=False, indent=1))
