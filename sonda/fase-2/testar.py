"""Testes do leitor, das políticas, da conferência e do veredito, sem banco: python3 testar.py PASTA-DE-TESTE-V PASTA-DE-TESTE-F"""
import copy, io, json, os, shutil, sys, tempfile
import conferir, leitor, politicas, veredito

# leitor: acha na emenda dos blocos e uma vez só; tira os cabeçalhos do WAL, que cortam a assinatura ao meio
leitor.BLOCO = 8192
a, b = bytes(range(64)), bytes(range(100, 164)); texto = b"\xff" * 8160 + a + b"\xff" * 9000 + b + a
assert leitor.procurar(io.BytesIO(texto), {"a": a, "x": a, "b": b, "c": b"nunca" * 9}) == ({"a": [8160, 17288], "x": [8160, 17288], "b": [17224]}, len(texto))
seg = bytearray(b"\0" * leitor.SEGMENTO * 2)
def corta(inicio, cabecalho): seg[inicio - 30:inicio] = a[:30]; seg[inicio:inicio + cabecalho] = b"\xee" * cabecalho; seg[inicio + cabecalho:inicio + cabecalho + 34] = a[30:]
corta(8192 * 5, 24); corta(leitor.SEGMENTO, 40)
assert len(leitor.procurar(leitor.SemCabecalhos(io.BytesIO(bytes(seg))), {"a": a})[0]["a"]) == 2 and not leitor.procurar(io.BytesIO(bytes(seg)), {"a": a})[0]

# políticas: aplicadas ciclo a ciclo, dão a lista escrita à mão no conferir.py e o ciclo previsto por H1
for pol in politicas.POLITICAS:
    tem = []
    for n in range(17):
        tem = politicas.guardar(pol, tem + [n] * politicas.recebe(pol, n), n); assert tem == conferir.backups_esperados(pol, n), (pol, n, tem)
    for c in range(1, 6): assert min(n for n in range(c, 17) if conferir.backups_esperados(pol, n)[0] >= c) == politicas.previsto(pol, c) == conferir.previsto(pol, c)
assert [politicas.pedido_da_semente(s) for s in range(21, 26)] == [1, 2, 3, 4, 5]

# conferência: uma execução de teste que vale, e um defeito por vez
def mudar(base, nome, funcao):
    with tempfile.TemporaryDirectory() as d:
        p = f"{d}/x"; shutil.copytree(base, p); t = funcao(open(f"{p}/{nome}").read()); open(f"{p}/{nome}", "w").write(t); return conferir.conferir(p)
def registro(f):
    def g(t): r = json.loads(t); f(r); return json.dumps(r)
    return g
def leitura(quando, f):
    def g(t):
        ls = [json.loads(l) for l in t.splitlines()]; alvo = [l for l in ls if quando(l)]; assert alvo; f(alvo[0]); return "\n".join(map(json.dumps, ls))
    return g
def espera(c, situacao, criterio, para=False): assert (c["situacao"], bool(c["para_a_rodada"])) == (situacao, para) and (criterio is None or criterio in c["falhas"]), (c["situacao"], c["para_a_rodada"], c["falhas"])
def onde(o, fim, ciclo=None): return lambda l: l["onde"] == o and l["parte"].endswith(fim) and ciclo in (None, l["ciclo"])
def tirar(tipo, classe): return lambda l: l[tipo][classe].pop()
for base in sys.argv[1:3]:
    pedido = json.load(open(f"{base}/registro.json"))["pedido"]
    espera(conferir.conferir(base), "vale", None)
    L, R = (lambda q, f: mudar(base, "leituras.jsonl", leitura(q, f))), (lambda f: mudar(base, "registro.json", registro(f)))
    espera(R(lambda r: r["postgres"].update(server_version="17.2")), "nao_vale", "1")
    for q, classe in ((onde("backup", "tabela"), "texto"), (onde("backup", "indice"), "hnsw"), (onde("wal", "esquecimento"), "heap"), (onde("wal", "limpeza"), "texto"), (onde("wal", "escrita", 9), "heap"),
                      (onde("repositorio-diaria", "wal", 16), "heap"), (onde("servidor", "tabela", 16), "heap")): espera(L(q, tirar("controle", classe)), "nao_vale", "2", True)
    espera(L(onde("backup", "outros"), lambda l: l.update(histograma=[80, 100])), "nao_vale", "2", True)
    espera(L(onde("servidor", "pg_wal", 9), lambda l: l["controle"]["heap"].clear()), "vale", None)                  # a exceção declarada na régua
    espera(L(onde("wal", "escrita", 3), lambda l: l["negativo"]["heap"].append(1)), "nao_vale", "3", True)
    espera(L(onde("backup", "00/tabela"), tirar("sonda", "texto")), "nao_vale", "4", True)
    espera(R(lambda r: r.update(linhas_esquecidas=1)), "nao_vale", "5"); espera(R(lambda r: r["ciclos"][3].update(verificado=False)), "nao_vale", "5")
    espera(R(lambda r: r["ciclos"][3]["partes_do_wal"]["03/escrita"].pop()), "nao_vale", "5"); espera(R(lambda r: r["arquivamento"].update(falhas=1)), "nao_vale", "5")
    espera(mudar(base, "limpeza.log", lambda t: t.replace("LIMPEZA TERMINOU\n", "")), "nao_vale", "5")
    espera(R(lambda r: r["ciclos"][14]["repositorios"]["semanal"]["backup"].insert(0, "00")), "nao_vale", "6"); espera(R(lambda r: r["ciclos"][9]["repositorios"]["diaria"]["wal"].pop(0)), "nao_vale", "6")
    espera(L(onde("repositorio-diaria", "tabela", 16), lambda l: l["sonda"]["heap"].append(99)), "nao_vale", "7"); espera(L(onde("servidor", "indice", 0), lambda l: l.update(bytes=1)), "nao_vale", "7")
    espera(L(onde("repositorio-semanal", "wal", 16), lambda l: l["sonda"]["heap"].append(99)), "nao_vale", "7")
    espera(R(lambda r: r["postgres"].update(archive_mode="off")), "nao_vale", "8"); espera(mudar(base, "leituras.jsonl", lambda t: "\n".join(t.splitlines()[:-1])), "nao_vale", "8")
    espera(R(lambda r: (r.update(codigo=1), r["ciclos"].pop())), "parou", None); espera(R(lambda r: (r.update(codigo=143), r["ciclos"].pop(), r["tempos"].update(total=19801))), "parou", None, True)
    assert "imagens de página" in L(onde("wal", "esquecimento"), lambda l: l["formas"]["imagens"]["controle"]["heap"].clear())["avisos"][0]
    assert L(onde("servidor", "pg_wal", 9), lambda l: l["controle"]["heap"].clear())["pg_wal_minimo"] == [9]
    espera(L(onde("wal", "escrita", 3), lambda l: l.update(waldump="No space left on device")), "nao_vale", "8")
    def trocada(t):                                                              # a mesma contagem, com outra sonda
        ls = [json.loads(l) for l in t.splitlines()]
        for l in ls:
            if l["ciclo"] == 16 and l["parte"] == "16/durante-o-backup": l["sonda"]["heap"] = [1]
            if l["ciclo"] == 16 and l["onde"].startswith("repositorio") and l["parte"] == "wal": l["sonda"]["heap"] = [2]
        return "\n".join(map(json.dumps, ls))
    espera(mudar(base, "leituras.jsonl", trocada), "nao_vale", "7")
    def cega(t): return "\n".join(json.dumps(json.loads(l) | {"sonda": {c: [] for c in ("heap", "hnsw", "texto")}}) for l in t.splitlines())
    espera(mudar(base, "leituras.jsonl", cega), "nao_vale", "4", True)
    espera(R(lambda r: r.update(codigo=1)), "nao_vale", "8"); espera(R(lambda r: r.pop("corte_de_remocao")), "nao_vale", "8")
    espera(mudar(base, "registro.json", lambda t: t[:200]), "parou", None)       # registro cortado: as leituras ainda são conferidas
    with tempfile.TemporaryDirectory() as d:
        espera(conferir.conferir(d), "parou", None)
        ls = open(f"{base}/leituras.jsonl").read().splitlines(); l = json.loads(ls[0]); l["negativo"]["heap"].append(1)
        open(f"{d}/leituras.jsonl", "w").write(json.dumps(l)); assert "3" in conferir.conferir(d)["falhas"] and conferir.conferir(d)["para_a_rodada"]

    # a conta do repositório: uma sonda a mais, só num lugar, muda o prazo exatamente até aquele arquivo sair
    def com(q): return L(q, lambda l: l["sonda"]["heap"].append(77))["repositorios"]
    limpo = conferir.conferir(base)["repositorios"]; fora = com(onde("backup", "outros", pedido + 2))
    assert [fora[p]["zera"] for p in fora] == [limpo[p]["zera"] for p in limpo] and (limpo["diaria"]["zera"] is None or fora["diaria"]["zera_todos"] == pedido + 9)
    if "/F" in base:
        assert com(onde("backup", "tabela", 9))["diaria"]["zera"] == 16 and com(onde("backup", "tabela", 9))["semanal"]["zera"] == 14
        assert com(onde("backup", "indice", 14))["semanal"]["zera"] is None and com(onde("wal", "durante-o-backup", 7))["semanal"]["zera"] is None
        x = com(onde("wal", "escrita", 8)); assert (x["diaria"]["zera"], x["semanal"]["zera"]) == (14, None)          # o WAL do ciclo 8 sai com o backup 7

# veredito: um caso para cada leitura possível
def rodada(zera=None, resto=lambda pol, s: 3, esquecimento=lambda m, s: 20):
    ex = {}
    for m in "VF":
        for s in range(21, 26):
            c = {"avisos": [], "esquecimento": esquecimento(m, s), "repositorios": {}}
            for pol in ("diaria", "semanal"):
                p = conferir.previsto(pol, s - 20); n = resto(pol, s) if m == "V" else 0
                c["repositorios"][pol] = {"previsto": p, "zera": (zera or {}).get((pol, s), p), "ciclos": [{"tabela_depois_da_limpeza": n, "tabela_por_backup": {7: n, 14: n}}] * 17}
            ex[m, s] = c
    return ex
def le(ex): return [v["leitura"] for k, v in veredito.decidir(ex).items() if k.startswith("H")]
assert le(rodada()) == ["confirmada"] * 3
assert le(rodada({("diaria", 21): None}))[0] == "inconclusiva" and le(rodada({("semanal", s): 15 for s in (21, 22, 23)}))[0] == "descartada"
assert le(rodada({("diaria", 21): 9, ("diaria", 22): 9, ("semanal", 23): 9}))[0] == "inconclusiva"
assert le(rodada(resto=lambda p, s: 0))[1] == "descartada" and le(rodada(resto=lambda p, s: int(s != 22)))[1] == "inconclusiva"
assert le(rodada(esquecimento=lambda m, s: 18 if (m, s) == ("V", 23) else 20))[2] == "inconclusiva"
assert le(rodada(esquecimento=lambda m, s: 1))[2] == "descartada" and le(rodada(esquecimento=lambda m, s: 19))[2] == "confirmada"
menos = rodada(); del menos["V", 22]; assert le(menos) == ["confirmada", "inconclusiva", "inconclusiva"]
print("testes: ok")
