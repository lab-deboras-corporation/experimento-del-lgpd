"""Aplica a tabela "Como se decide" da régua da fase 1 às execuções válidas. Escrito e enviado antes da rodada.

  python3 veredito.py PASTA     # PASTA/A11, PASTA/B11, ..., cada uma com conferencia.json e paginas-depois.json

Execução que falta ou não vale deixa inconclusivas as hipóteses que dependem dela.
"""
import json, os, sys
from collections import Counter, defaultdict
from statistics import median

CELULAS, SEMENTES, LINHAS, DEPOIS = "ABCD", range(11, 16), 1_000_000, "depois-vacuum-tabela heap"
PARES = {"B menos A": "BA", "D menos C": "DC"}

def carregar(pasta):
    ex, entradas = {}, {}
    for c in CELULAS:
        for s in SEMENTES:
            p = os.path.join(pasta, f"{c}{s}")
            if not os.path.exists(f"{p}/conferencia.json"): continue
            conf = json.load(open(f"{p}/conferencia.json"))
            if conf["situacao"] == "vale" and (conf["celula"], conf["semente"], conf["linhas"]) == (c, s, LINHAS):
                if entradas.setdefault(s, conf["entrada_sha256"]) != conf["entrada_sha256"]: sys.exit(f"{c}{s}: dados diferentes dos das outras células da semente")
                ex[c, s] = {"resto": conf["sondas_com_resto"][DEPOIS], "copias": json.load(open(f"{p}/paginas-depois.json"))["conferidas"]}
    return ex

def diferencas(ex, x, y): return [ex[x, s]["resto"] - ex[y, s]["resto"] for s in SEMENTES]

def h1(ex):
    d = {n: diferencas(ex, *p) for n, p in PARES.items()}
    if all(v >= 5 for ds in d.values() for v in ds): return "confirmada", d
    return ("descartada" if all(median(ds) < 5 for ds in d.values()) else "inconclusiva"), d

def acerto(certas, total):
    """passa | falha | baixo | fora, para uma classe de cópias de uma célula."""
    if total < 10: return "fora"
    if certas < 0.8 * total: return "baixo"
    return "passa" if (total - certas <= 1 if total < 20 else certas >= 0.95 * total) else "falha"

def h2(ex):
    contas, notas = {}, {}
    for c in CELULAS:
        copias = [x for s in SEMENTES for x in ex[c, s]["copias"]]
        for classe in ("sobra", "apagada"):
            t = [x["observada"] == classe for x in copias if x["previsao"] == classe]
            contas[f"{c} {classe}"] = [sum(t), len(t)]; notas[c, classe] = acerto(sum(t), len(t))
    if "baixo" in notas.values(): return "descartada", contas
    decide = all(any(notas[c, k] != "fora" for k in ("sobra", "apagada")) for c in CELULAS)
    teste = all(notas[c, k] == "passa" for c in "AC" for k in ("sobra", "apagada"))
    return ("confirmada" if decide and teste and "falha" not in notas.values() else "inconclusiva"), contas

def h3(ex):
    contas, votos = {}, []
    for c in "BD":
        restantes = [(s, x) for s in SEMENTES for x in ex[c, s]["copias"] if x["observada"] == "sobra"]
        n = Counter(x["origem"] for _, x in restantes); por_sonda = defaultdict(set)
        for s, x in restantes: por_sonda[s, x["sonda"]].add(x["origem"])
        contas[c] = {"copias": dict(n), "sondas": dict(Counter("+".join(sorted(o)) for o in por_sonda.values()))}
        a, m = n["anterior"], n["marcada"]
        votos.append(None if a + m == 0 or n["indeterminada"] > 0.1 * len(restantes) else (a > m) - (a < m))
    return {(1, 1): "confirmada", (-1, -1): "descartada"}.get(tuple(votos), "inconclusiva"), contas

def fator1(ex):
    d = {"C menos A": diferencas(ex, "C", "A"), "D menos B": diferencas(ex, "D", "B")}
    return ("muda o resto" if any(min(ds) >= 5 or max(ds) <= -5 for ds in d.values()) else "sem efeito detectado"), d

def caminho(ex):
    """Sondas com resto em B e D sem linha viva com vetor depois da versão marcada. 
    A cópia anterior em outra página não tem vizinha a olhar (None). Sonda com resto e sem cópia marcada conta como 'com'."""
    por_sonda = defaultdict(list)
    for c in "BD":
        for s in SEMENTES:
            for x in ex[c, s]["copias"]:
                if x["observada"] == "sobra": por_sonda[c, s, x["sonda"]].append(x["vizinha_viva"])
    r = {c: [sum(set(vs) - {None} == {False} for k, vs in por_sonda.items() if k[0] == c), sum(k[0] == c for k in por_sonda)] for c in "BD"}
    return ("sim" if all(t and n >= 0.9 * t for n, t in r.values()) else "não"), r

def extremo(ex):
    a = [ex["A", s]["resto"] for s in SEMENTES]
    return ("reproduzido" if min(a) <= 1 else "não reproduzido: continua sem causa"), a

PERGUNTAS = {"H1, a marca": (h1, "ABCD"), "H2, a posição": (h2, "ABCD"), "H3, a geração morta": (h3, "BD"), "Fator 1, VACUUM ANALYZE antes": (fator1, "ABCD"),
             "A posição é o caminho da marca": (caminho, "BD"), "O 1 de 20 da segunda série": (extremo, "A")}

def decidir(ex):
    r = {"execucoes_validas": len(ex), "resto_na_tabela": {c: [ex[c, s]["resto"] if (c, s) in ex else None for s in SEMENTES] for c in CELULAS}}
    for nome, (f, celulas) in PERGUNTAS.items():
        falta = [f"{c}{s}" for c in celulas for s in SEMENTES if (c, s) not in ex]
        r[nome] = dict(zip(("leitura", "conta"), ("inconclusiva", {"falta": falta}) if falta else f(ex)))
    r["erros_da_previsao"] = [f"{c}{s} {x['sonda']}, página {x['pagina']}, posição {x['posicao']}: prevista {x['previsao']}, {x['observada']}"
                              for (c, s), e in sorted(ex.items()) for x in e["copias"] if x["previsao"] != x["observada"]]
    return r

if __name__ == "__main__": print(json.dumps(decidir(carregar(sys.argv[1])), ensure_ascii=False, indent=1))
