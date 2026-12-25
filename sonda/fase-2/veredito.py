"""Aplica a tabela "Como se decide" da régua da fase 2 às execuções válidas. Escrito e enviado antes da rodada.

  python3 veredito.py PASTA     # PASTA/V21, PASTA/F21, ..., cada uma com conferencia.json

Execução que falta ou não vale deixa inconclusivas as hipóteses que dependem dela.
"""
import json, os, sys

METODOS, SEMENTES, POLITICAS, LINHAS, ULTIMO = "VF", range(21, 26), ("diaria", "semanal"), 100_000, 16

def carregar(pasta, sementes=SEMENTES, linhas=LINHAS):
    ex, entradas = {}, {}
    for m in METODOS:
        for s in sementes:
            p = os.path.join(pasta, f"{m}{s}", "conferencia.json")
            if not os.path.exists(p): continue
            c = json.load(open(p))
            if c["situacao"] != "vale" or (c["metodo"], c["semente"], c["linhas"]) != (m, s, linhas): continue
            if entradas.setdefault(s, c["entrada_sha256"]) != c["entrada_sha256"]: sys.exit(f"{m}{s}: dados diferentes dos do outro método na mesma semente")
            ex[m, s] = c
    return ex

def h1(ex):
    conta = {pol: {s: {k: ex["F", s]["repositorios"][pol][k] for k in ("previsto", "zera")} for s in SEMENTES} for pol in POLITICAS}
    erros = {pol: sum(x["zera"] != x["previsto"] for x in conta[pol].values()) for pol in POLITICAS}
    return ("confirmada" if not any(erros.values()) else "descartada" if max(erros.values()) >= 3 else "inconclusiva"), conta

def h2(ex):
    conta = {}
    for pol in POLITICAS:
        for s in SEMENTES:
            r = ex["V", s]["repositorios"][pol]; no_previsto = r["ciclos"][r["previsto"]]; mais_novo = list(no_previsto["tabela_por_backup"].values())[-1]
            conta[f"{pol} {s}"] = {"tabela_depois_da_limpeza": no_previsto["tabela_depois_da_limpeza"], "backup_mais_novo": mais_novo, "no_16": r["ciclos"][ULTIMO]["tabela_depois_da_limpeza"], "zera": r["zera"]}
    com = sum(x["tabela_depois_da_limpeza"] > 0 for x in conta.values())
    return ("confirmada" if com == len(conta) else "descartada" if com == 0 else "inconclusiva"), conta

def h3(ex):
    conta = {s: {m: ex[m, s]["esquecimento"] for m in METODOS} for s in SEMENTES}
    if all(min(x.values()) >= 19 for x in conta.values()): return "confirmada", conta
    return ("descartada" if all(max(x.values()) <= 1 for x in conta.values()) else "inconclusiva"), conta

PERGUNTAS = {"H1, a regra de retenção": (h1, "F"), "H2, o backup leva o resto": (h2, "V"), "H3, o pedido regrava": (h3, "VF")}

def decidir(ex):
    r = {"execucoes_validas": len(ex), "avisos": {f"{m}{s}": c["avisos"] for (m, s), c in ex.items() if c["avisos"]}}
    for nome, (f, metodos) in PERGUNTAS.items():
        falta = [f"{m}{s}" for m in metodos for s in SEMENTES if (m, s) not in ex]
        r[nome] = dict(zip(("leitura", "conta"), ("inconclusiva", {"falta": falta}) if falta else f(ex)))
    return r

if __name__ == "__main__": print(json.dumps(decidir(carregar(sys.argv[1])), ensure_ascii=False, indent=1))
