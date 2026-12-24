"""Testes da conferência e do veredito, sem banco: python3 testar.py PASTA-DE-UMA-EXECUÇÃO-DE-TESTE-DA-CÉLULA-B"""
import copy, json, os, shutil, sys, tempfile
import conferir, paginas, veredito

base = sys.argv[1]
def mudar(nome, funcao):
    d = tempfile.mkdtemp(); p = f"{d}/x"; shutil.copytree(base, p); a = f"{p}/{nome}"
    t = funcao(open(a).read()); open(a, "w").write(t); c = conferir.conferir(p); shutil.rmtree(d); return c
def registro(**k): return lambda t: json.dumps(json.loads(t) | k)
def linha(i, **k): return lambda t: "\n".join(json.dumps(json.loads(l) | k) if j == i else l for j, l in enumerate(t.splitlines()))
def espera(c, situacao, criterio, para=False):
    assert (c["situacao"], bool(c["para_a_rodada"])) == (situacao, para) and (criterio is None or criterio in c["falhas"]), c

espera(conferir.conferir(base), "vale", None)
reg = json.load(open(f"{base}/registro.json"))
espera(mudar("registro.json", registro(postgres=reg["postgres"] | {"server_version": "17.2"})), "nao_vale", "1")
espera(mudar("sondas.jsonl", linha(6, controles_achados=4)), "nao_vale", "2", True)
espera(mudar("negativos.jsonl", linha(2, sondas_com_resto=1)), "nao_vale", "3", True)
espera(mudar("negativos.jsonl", linha(2, bytes_lidos=1)), "nao_vale", "3", True)
espera(mudar("sondas.jsonl", linha(0, sondas_com_resto=19)), "nao_vale", "4", True)
espera(mudar("registro.json", registro(linhas_marcadas=24)), "nao_vale", "5")
espera(mudar("registro.json", registro(contadores_no_fim={"vacuum": 1, "autovacuum": 1})), "nao_vale", "5")
espera(mudar("vacuum.log", lambda t: t.replace("0 are dead but", "3 are dead but", 1)), "nao_vale", "6")
espera(mudar("vacuum.log", lambda t: t.removesuffix("VACUUM\n")), "nao_vale", "6")
espera(mudar("paginas-depois.json", lambda t: json.dumps(json.loads(t) | {"copias": json.loads(t)["copias"][1:]})), "nao_vale", "7")
espera(mudar("previsao.json", lambda t: t + " "), "nao_vale", "8")
espera(mudar("registro.json", registro(postgres=reg["postgres"] | {"shared_buffers": "1 8kB"})), "nao_vale", "8")
espera(mudar("negativos.jsonl", lambda t: "\n".join(t.splitlines()[:4])), "nao_vale", "8")     # já tinha lido o resto
tudo, corte = tempfile.mkdtemp(), lambda t, n: "\n".join(t.splitlines()[:n])
shutil.copytree(base, f"{tudo}/x"); [open(f"{tudo}/x/{n}", "w").write(corte(open(f"{base}/{n}").read(), k)) for n, k in (("sondas.jsonl", 6), ("negativos.jsonl", 4))]
espera(conferir.conferir(f"{tudo}/x"), "parou", None)
open(f"{tudo}/x/registro.json", "w").write(json.dumps(reg | {"codigo": 143, "tempos": reg["tempos"] | {"total": 19801}}))
espera(conferir.conferir(f"{tudo}/x"), "parou", None, True); shutil.rmtree(tudo)

# páginas: as vivas vão para o fim, na ordem dos ponteiros, e o que elas não cobrem sobra
l = lambda lp, ini, tam, xmax=0, tipo=1: dict(lp=lp, inicio=ini, tamanho=tam, tipo=tipo, xmin=1, xmax=xmax)
p = {"linhas": [l(1, 6192, 2000), l(2, 4192, 2000, 9), l(3, 2192, 2000), l(4, 2152, 40)]}
assert paginas.previsao(p, 4700) == "apagada" and paginas.previsao(p, 2700) == "sobra"   # a 3 sobe para 4192; 2700 fica livre
assert paginas.previsao({"linhas": [l(1, 6192, 2000), l(2, 4192, 2000)]}, 2700) == "sobra"

# veredito: um caso para cada leitura possível
def copia(prev="sobra", obs=None, origem="marcada", viz=False, sonda=1): return dict(pagina=1, posicao=2, sonda=f"sonda-{sonda}", previsao=prev, observada=obs or prev, origem=origem, vizinha_viva=viz)
def rodada(a=6, b=20, **k):
    sem = [copia(sonda=i) for i in range(6)] + [copia("apagada", sonda=i) for i in range(6, 20)]
    com = [copia(sonda=i) for i in range(20)]
    return {(c, s): {"resto": a if c in "AC" else b, "copias": copy.deepcopy(k.get(c, sem if c in "AC" else com))} for c in "ABCD" for s in range(11, 16)}
def leitura(ex, nome): return next(v["leitura"] for k, v in veredito.decidir(ex).items() if k.startswith(nome))
r = rodada(); assert [leitura(r, n) for n in ("H1", "H2", "H3", "Fator", "A posição", "O 1")] == ["confirmada", "confirmada", "descartada", "sem efeito detectado", "sim", "não reproduzido: continua sem causa"]
r["B", 12]["resto"] = 10; assert leitura(r, "H1") == "inconclusiva"
assert leitura(rodada(6, 8), "H1") == "descartada" and leitura(rodada(1), "O 1") == "reproduzido"
assert leitura(rodada(A=[copia()] * 3 + [copia(obs="apagada")] * 3 + [copia("apagada")] * 14), "H2") == "descartada"
assert leitura(rodada(A=[copia("apagada")] * 20), "H2") == "inconclusiva"
assert leitura(rodada(A=[copia()] * 9 + [copia(obs="apagada")] + [copia("apagada")] * 10), "H2") == "inconclusiva"
assert [veredito.acerto(*x) for x in ((9, 9), (9, 10), (18, 19), (17, 19), (19, 20), (15, 20))] == ["fora", "passa", "passa", "falha", "passa", "baixo"]
ant = [copia(origem="anterior", viz=None, sonda=i) for i in range(20)]; ind = [copia(origem="indeterminada", viz=None)] * 3 + [copia()] * 17
assert leitura(rodada(B=ant, D=ant), "H3") == "confirmada" and leitura(rodada(B=ant), "H3") == "inconclusiva" and leitura(rodada(B=ind), "H3") == "inconclusiva"
assert leitura(rodada(B=ant), "A posição") == "não"
duas = [copia(sonda=i) for i in range(20)] + [copia(origem="anterior", viz=None, sonda=i) for i in range(20)]
assert leitura(rodada(B=duas), "A posição") == "sim" and leitura(rodada(B=[copia(viz=True)] + duas), "A posição") == "sim"
assert veredito.decidir(rodada(A=[copia(obs="apagada")]))["erros_da_previsao"][0] == "A11 sonda-1, página 1, posição 2: prevista sobra, apagada"
d = tempfile.mkdtemp(); [shutil.copytree(base, f"{d}/{c}91") for c in "BD"]; conferir.principal(f"{d}/B91")
assert veredito.carregar(d) == {}; veredito.SEMENTES, veredito.LINHAS = [91], 10000; assert list(veredito.carregar(d)) == [("B", 91)]; veredito.SEMENTES = range(11, 16); shutil.rmtree(d)
r = rodada(); [r["C", s].update(resto=12) for s in range(11, 16)]; assert leitura(r, "Fator") == "muda o resto"
r = rodada(); del r["D", 13]; assert leitura(r, "H1") == leitura(r, "H3") == "inconclusiva" and leitura(r, "O 1") != "inconclusiva"
print("testes: ok")
