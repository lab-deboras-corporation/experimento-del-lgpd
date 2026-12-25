"""Testes da conferência e do veredito, sem banco: python3 testar.py PASTA-S PASTA-C PASTA-F (execuções de teste que valem). O leitor é o da fase 2, testado lá."""
import json, os, shutil, sys, tempfile
import conferir, veredito

def mudar(base, nome, funcao):
    with tempfile.TemporaryDirectory() as d:
        p = f"{d}/x"; shutil.copytree(base, p); t = funcao(open(f"{p}/{nome}").read()); open(f"{p}/{nome}", "w").write(t); return conferir.conferir(p)
def registro(f):
    def g(t): r = json.loads(t); f(r); return json.dumps(r)
    return g
def leitura(n, lado, parte, f):
    def g(t):
        ls = [json.loads(l) for l in t.splitlines()]; alvo = [l for l in ls if (l["leitura"], l["lado"], l["parte"]) == (n, lado, parte)]; assert len(alvo) == 1; f(alvo[0]); return "\n".join(map(json.dumps, ls))
    return g
def espera(c, situacao, criterio, para=False): assert (c["situacao"], bool(c["para_a_rodada"])) == (situacao, para) and set(c["falhas"]) == set(criterio or ""), (c["situacao"], c["para_a_rodada"], c["falhas"])

# conferência: uma execução de teste que vale, e um defeito por vez, que tem de cair no critério certo e só nele
for base in sys.argv[1:4]:
    celula = json.load(open(f"{base}/registro.json"))["celula"]; espera(conferir.conferir(base), "vale", None)
    L, R = (lambda n, lado, parte, f: mudar(base, "leituras.jsonl", leitura(n, lado, parte, f))), (lambda f: mudar(base, "registro.json", registro(f)))
    espera(R(lambda r: r["postgres"]["replica"].update(server_version="18.6")), "nao_vale", "1")
    for lado in conferir.LADOS:
        for parte, classe in (("pg_wal", "heap"), ("pg_wal", "texto"), ("outros", "heap")): espera(L(2, lado, parte, lambda l: l["controle"][classe].pop()), "nao_vale", "2", True)
        espera(L(4, lado, "tabela", lambda l: l["controle"]["texto"].pop()), "nao_vale", "28", True)          # também difere do sonda2.py
        espera(L(3, lado, "outros", lambda l: l["negativo"]["heap"].append(1)), "nao_vale", "3", True)
        espera(L(1, lado, "indice", lambda l: l["sonda"]["hnsw"].pop()), "nao_vale", "48", True)
        espera(L(3, lado, "tabela", lambda l: l["sonda"]["heap"].append(99)), "nao_vale", "8"); espera(R(lambda r: r["postgres"][lado].update(data_checksums="off")), "nao_vale", "9")
    espera(R(lambda r: r.update(linhas_esquecidas=1)), "nao_vale", "5"); espera(R(lambda r: r.update(linhas_trafego=1)), "nao_vale", "5")
    espera(mudar(base, "limpeza.log", lambda t: t.replace("LIMPEZA TERMINOU\n", "")), "nao_vale", "5")
    espera(mudar(base, "limpeza.log", lambda t: t.replace("0 are dead but not yet", "3 are dead but not yet").replace("\n0 dead row versions cannot", "\n3 dead row versions cannot")), "nao_vale", "5")
    # fator: checkpoint a mais, a menos ou fora do meio; e um trecho que não foi lido não passa por "sem checkpoint"
    T = lambda f: R(lambda r: f(r["trecho"]))
    espera(T(lambda t: t["checkpoint_redo"].append(1)), "nao_vale", "6"); espera(T(lambda t: t.update(updates_na_tabela=0)), "nao_vale", "6")
    espera(R(lambda r: r.update(trecho={"erro": "x"})), "nao_vale", "6")
    if celula != "F": espera(T(lambda t: t["passadas"]["PRUNE_VACUUM_CLEANUP"].update(registros=0, primeiro=None)), "nao_vale", "6")
    if celula == "C":
        espera(T(lambda t: t["checkpoint_redo"].clear()), "nao_vale", "6")
        for passada, lado in (("PRUNE_VACUUM_SCAN", "primeiro"), ("PRUNE_VACUUM_CLEANUP", "ultimo")): espera(T(lambda t: t.update(checkpoint_redo=[t["passadas"][passada][lado]])), "nao_vale", "6")
    # réplica: pausa, posições, streaming, conflito e CHECKPOINT que não gravou
    P = lambda n, f: R(lambda r: f(r["leituras"][n - 1], r["marcos"]))
    espera(P(2, lambda p, m: p["antes"].update(aplicada=m["antes_da_limpeza"] + 1)), "nao_vale", "7"); espera(P(2, lambda p, m: p["depois"].update(aplicada=m["depois_do_update"] - 1)), "nao_vale", "7")
    espera(P(2, lambda p, m: p["antes"].update(recebida=p["primario"] - 1)), "nao_vale", "7"); espera(P(3, lambda p, m: p["antes"].update(aplicada=p["primario"] - 1)), "nao_vale", "7")
    espera(P(2, lambda p, m: p["depois"].update(pausa="not paused")), "nao_vale", "7"); espera(P(4, lambda p, m: p["depois"].update(streaming=[])), "nao_vale", "7")
    espera(P(3, lambda p, m: p["depois"].update(conflitos=1)), "nao_vale", "7"); espera(P(1, lambda p, m: p["antes"].update(em_recuperacao=False)), "nao_vale", "7")
    for n in range(1, 5): espera(P(n, lambda p, m: p.update(redo_replica=p["redo_replica_antes"])), "nao_vale", "7")
    espera(R(lambda r: r["marcos"].pop("depois_do_update")), "nao_vale", "7")
    # registro
    espera(mudar(base, "leituras.jsonl", lambda t: "\n".join(t.splitlines()[:-1])), "nao_vale", "9"); espera(mudar(base, "leituras.jsonl", lambda t: t + t.splitlines()[-1]), "nao_vale", "9")
    espera(mudar(base, "wal-limpeza.txt", lambda t: ""), "nao_vale", "9"); espera(R(lambda r: r.update(codigo=1)), "nao_vale", "9"); espera(R(lambda r: r.update(slots_no_fim={"primario": 1, "replica": 0})), "nao_vale", "9")
    espera(L(3, "replica", "tabela", lambda l: l.update(listados=1)), "nao_vale", "9"); espera(R(lambda r: r["postgres"]["replica"].update(hot_standby_feedback="on")), "nao_vale", "9"); espera(R(lambda r: r["postgres"]["replica"].pop("extensoes")), "nao_vale", "9")
    # parou: o que foi lido ainda é conferido
    espera(R(lambda r: (r.update(codigo=1), r["leituras"].pop())), "parou", None); espera(R(lambda r: (r.update(codigo=143), r["leituras"].pop(), r["tempos"].update(total=19801))), "parou", None, True)
    espera(mudar(base, "registro.json", lambda t: t[:200]), "parou", "1")
    with tempfile.TemporaryDirectory() as d:
        espera(conferir.conferir(d), "parou", "1"); l = json.loads(open(f"{base}/leituras.jsonl").readline()); l["negativo"]["heap"].append(1)
        open(f"{d}/leituras.jsonl", "w").write(json.dumps(l)); espera(conferir.conferir(d), "nao_vale", "13", True)
    trocada = L(3, "replica", "tabela", lambda l: l.update(copias=[["sonda", 1, "heap", "doc", 0]])); assert trocada["mesmas_posicoes_na_tabela"][3] is False

assert conferir.momentos_da_imagem({"UPDATE+imagem > PRUNE_VACUUM_SCAN > PRUNE_VACUUM_CLEANUP": 5, "PRUNE_VACUUM_SCAN+imagem > PRUNE_VACUUM_CLEANUP+imagem": 3, "PRUNE_VACUUM_SCAN > PRUNE_VACUUM_CLEANUP": 2}) == \
    {"paginas": 10, "antes_da_poda": 5, "na_poda": 3, "na_segunda_passada": 3, "em_nenhuma": 2}

# veredito: um caso para cada leitura possível
TODAS = list(range(1, 21))
def rodada(muda=None):
    ex = {}
    for s in veredito.SEMENTES:
        for c in "SCF":
            p = [] if c == "F" else [1, 2, 3]; x = {str(n): {lado: {"tabela": [], "indice": []} for lado in conferir.LADOS} for n in range(1, 5)}
            x["2"] = {"primario": {"tabela": p, "indice": []}, "replica": {"tabela": TODAS, "indice": TODAS}}
            for n in "34": x[n]["primario"]["tabela"] = p; x[n]["replica"]["tabela"] = p if c == "S" else []
            if muda: muda(c, s, x)
            ex[c, s] = {"sondas": x, "mesmas_posicoes_na_tabela": {}}
    return ex
def le(ex): return [v["leitura"] for k, v in veredito.decidir(ex).items() if k.startswith("H")]
def em(celula, sementes, f): return rodada(lambda c, s, x: f(x) if c == celula and s in sementes else None)
OK, DES, INC = "confirmada", "descartada", "inconclusiva"; tres, duas, cinco = range(31, 34), range(31, 33), range(31, 36)
assert le(rodada()) == [OK] * 4
so_na_replica = lambda x: x["4"]["replica"].update(indice=[7]); assert le(em("F", [31], so_na_replica)) == [DES, OK, OK, OK]
menor = lambda x: x["3"]["replica"].update(tabela=[1]); assert le(em("S", duas, menor)) == [OK, INC, OK, OK] and le(em("S", tres, menor)) == [OK, DES, OK, OK]
vazia = lambda x: [x["3"][lado].update(tabela=[]) for lado in conferir.LADOS]; assert le(em("S", [31], vazia)) == [OK, INC, OK, OK] and le(em("C", cinco, vazia)) == [OK, OK, INC, OK]
resto = lambda x: x["3"]["replica"].update(tabela=[1]); assert le(em("C", duas, resto)) == [OK, OK, INC, OK] and le(em("C", tres, resto)) == [OK, OK, DES, OK]
perdeu = lambda x: x["2"]["replica"].update(indice=TODAS[:-1]); assert le(em("F", duas, perdeu)) == [OK, OK, OK, INC] and le(em("F", tres, perdeu)) == [OK, OK, OK, DES]
sujo = lambda x: x["2"]["primario"].update(tabela=[1]); assert le(em("F", [31], sujo)) == [OK, OK, OK, INC] and le(em("S", [31], sujo)) == [OK] * 4
def sem(ex, *ks): return {k: v for k, v in ex.items() if k not in ks}
assert le(sem(rodada(), ("S", 35))) == [INC, INC, OK, INC] and le(sem(em("S", tres, menor), ("S", 35))) == [INC, DES, OK, INC] and le(sem(em("F", [31], so_na_replica), ("C", 32)))[0] == DES
assert veredito.decidir(rodada())["sonda_so_no_primario"].keys() == {f"C{s}" for s in cinco}
with tempfile.TemporaryDirectory() as d:                                         # só entra a que vale, da célula, da semente e do tamanho certos
    def por(nome, **k): os.makedirs(f"{d}/{nome}"); json.dump({"situacao": "vale", "celula": nome[0], "semente": int(nome[1:]), "linhas": 100_000, "entrada_sha256": {"a": 1}} | k, open(f"{d}/{nome}/conferencia.json", "w"))
    por("S31"); por("C31", situacao="nao_vale"); por("F31", linhas=20_000); por("S32", celula="C"); assert set(veredito.carregar(d)) == {("S", 31)}
    por("C33"); por("F33", entrada_sha256={"a": 2})
    try: veredito.carregar(d); raise AssertionError("dados diferentes na mesma semente deviam parar")
    except SystemExit: pass
print("testes: ok")
