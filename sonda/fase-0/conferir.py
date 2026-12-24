"""Confere uma execução contra os critérios 2 a 7 da régua da fase 0 (o 1 é do integridade.sh). Só lê arquivos.

  python3 conferir.py PASTA reduzida     # sai com 1 se algum critério falha
  python3 conferir.py PASTA capacidade   # cabe | nao_cabe | sem_conclusao; não reprova (sai com 0)

Grava PASTA/conferencia.json e imprime um resumo em Markdown.
"""
import json, os, re, sys

MOMENTOS = ["antes", "depois-update", "depois-vacuum", "depois-vacuum-full"]
LUGARES = {"heap": "tabela", "hnsw": "índice", "pg_wal": "WAL"}
ESPERADAS = [f"{m}-{l}" for m in MOMENTOS for l in LUGARES]
LIMITE_S = int(5.5 * 3600)
DISCO_CHEIO_KB = 100 * 1024
REFERENCIA = {"vector": "0.8.7", "pg_repack": "1.5.3"}
CAMPOS_PG = ["server_version", "extensao vector", "extensao pg_repack", "extensao pageinspect", "fillfactor doc", "slots de replicação",
             "wal_compression", "full_page_writes", "wal_level", "min_wal_size", "max_wal_size", "checkpoint_timeout", "shared_buffers",
             "maintenance_work_mem", "max_parallel_maintenance_workers"]
CAMPOS_RUNNER = ["imagem", "cpus", "memoria_kb", "numpy", "imagem_postgres"]

def main(pasta, tipo):
    def ler(nome):
        p = os.path.join(pasta, nome)
        return open(p, errors="replace").read().strip() if os.path.exists(p) else ""
    def leituras(texto):
        ls = []
        for l in texto.splitlines():
            if not l.startswith('{"rotulo"'): continue
            try: ls.append(json.loads(l))
            except json.JSONDecodeError: pass  # linha cortada (disco cheio, parada): conta como leitura ausente
        return {l["rotulo"]: l for l in ls}, [l["rotulo"] for l in ls]
    pares = lambda texto, sep: dict(l.split(sep, 1) for l in texto.splitlines() if sep in l)

    teste, servidor = ler("teste.log"), ler("servidor.log")
    pos, ordem = leituras(teste)
    neg, ordem_neg = leituras(ler("negativos.jsonl"))
    pg, runner = pares(ler("postgres.txt"), "|"), pares(ler("runner.txt"), "=")
    falhas = {str(i): [] for i in range(2, 8)}
    def exigir(criterio, condicao, motivo):
        if not condicao: falhas[criterio].append(motivo)

    # 2. imagem
    versao = pg.get("server_version", "")
    exigir("2", re.match(r"18\.7\b", versao), f"servidor {versao or 'sem versão'}, esperado 18.7")
    for e in ("vector", "pg_repack", "pageinspect"):
        exigir("2", pg.get(f"extensao {e}"), f"extensão {e} não criada")
    diferencas = [f"{e} {pg.get('extensao ' + e)} (referência {v})" for e, v in REFERENCIA.items() if pg.get("extensao " + e) != v]

    # 3. ensaio completo, com prova de que o UPDATE e os dois VACUUM rodaram
    exigir("3", ler("codigo-ensaio.txt") == "0", f"código do script: {ler('codigo-ensaio.txt') or 'ausente'}")
    exigir("3", ler("codigo-rodar.txt") == "0", f"código do executor: {ler('codigo-rodar.txt') or 'ausente'}")
    exigir("3", ordem == ESPERADAS, f"leituras do script: {ordem}")
    for r, l in pos.items():
        exigir("3", l["bytes_lidos"] > 0, f"{r}: zero bytes lidos")
    exigir("3", re.search(r"^UPDATE 10000$", teste, re.M), "sem a linha UPDATE 10000")
    trecho = teste.split('"depois-update-pg_wal"')[-1].split('"depois-vacuum-heap"')[0]
    removidas = re.search(r"^tuples: (\d+) removed", trecho, re.M)
    exigir("3", removidas and int(removidas[1]) > 0, "VACUUM sem a linha tuples: da tabela com remoções")
    exigir("3", 'index "doc_hnsw"' in trecho, "VACUUM sem a linha do índice doc_hnsw")
    antes, depois = ler("arquivos-antes.txt").split("|"), ler("arquivos-depois.txt").split("|")
    exigir("3", len(antes) == len(depois) == 2 and all(a and d and a != d for a, d in zip(antes, depois)),
           f"VACUUM FULL sem prova: arquivos {antes} antes e {depois} depois")

    # 4 e 5. controles positivos e negativos
    for r in ESPERADAS:
        p, n = pos.get(r), neg.get(r)
        if p and not r.endswith("pg_wal"):
            exigir("4", p["controles_achados"] == p["de_controles"] == 5, f"{r}: {p['controles_achados']} de 5 controles")
        exigir("4", p, f"{r}: sem leitura")
        exigir("5", n, f"{r}: sem leitura negativa")
        if n:
            exigir("5", n["de_sondas"] == 20 and n["sondas_com_resto"] == 0, f"{r}: {n['sondas_com_resto']} de {n['de_sondas']} negativos achados")
        if n and p:
            exigir("5", n["bytes_lidos"] == p["bytes_lidos"] and n["controles_achados"] == p["controles_achados"],
                   f"{r}: a leitura negativa não viu o mesmo que a do script")
    exigir("5", ordem_neg == ESPERADAS, f"leituras negativas: {ordem_neg}")

    # 6. sondas antes do esquecimento
    for l in ("heap", "hnsw"):
        p = pos.get(f"antes-{l}")
        exigir("6", p and p["sondas_com_resto"] == p["de_sondas"] == 20, f"antes-{l}: {p and p['sondas_com_resto']} de 20 sondas")

    # 7. registro
    tempos = json.loads(ler("tempos-carga.json") or "{}")
    reais = [float(x) for x in re.findall(r"^real ([\d.]+)", teste, re.M)]
    if len(reais) == 2: tempos |= {"vacuum_s": reais[0], "vacuum_full_s": reais[1]}
    recursos = [l.split("\t") for l in ler("recursos.tsv").splitlines()]
    recursos = [tuple(map(int, l)) for l in recursos if len(l) == 3 and all(c.isdigit() for c in l)]
    numero = lambda nome: int(ler(nome)) if ler(nome).isdigit() else None
    tempos |= {"imagem_s": numero("imagem-s.txt"), "total_s": numero("total-s.txt")}
    registro = {
        "semente": ler("semente.txt"), "linhas": ler("linhas.txt"), "entrada_sha256": ler("entrada.sha256").splitlines(), "runner": runner, "postgres": pg,
        "opcoes_vacuum": ler("opcoes-vacuum.txt").splitlines(), "tempos": tempos,
        "tabela_e_indice_bytes_antes": ler("tamanhos-antes.txt"), "tabela_e_indice_bytes_depois": ler("tamanhos-depois.txt"),
        "disco_livre_kb": {"antes": numero("disco-antes-kb.txt"), "depois": numero("disco-depois-kb.txt"), "menor": min((r[1] for r in recursos), default=None)},
        "memoria_disponivel_menor_kb": min((r[2] for r in recursos), default=None)}
    def vazios(d, caminho=""):
        if isinstance(d, dict): return [v for k, x in d.items() for v in vazios(x, f"{caminho}/{k}")]
        return [caminho] if d in (None, "", []) else []
    faltam = vazios({k: v for k, v in registro.items() if k not in ("postgres", "runner")})
    faltam += [c for c in CAMPOS_PG if not pg.get(c)] + [c for c in CAMPOS_RUNNER if not runner.get(c)]
    faltam += [t for t in ("carga_s", "indice_s", "vacuum_s", "vacuum_full_s") if t not in tempos]
    faltam += [n for n, t in (("teste.log", teste), ("servidor.log", servidor)) if not t]
    exigir("7", not faltam, f"campos ausentes: {faltam}")

    # leitura
    def contagem(r):
        p = pos.get(r)
        if not p: return "sem leitura"
        achadas, ctl = p["sondas_com_resto"], p["controles_achados"]
        if r.endswith("pg_wal") and ctl < 5:
            return f"pelo menos {achadas} de 20 ({ctl}/5)" if achadas else f"sem conclusão ({ctl}/5)"
        return f"{achadas} de 20 ({ctl}/5)"
    falhas = {k: v for k, v in falhas.items() if v}
    saida = {"tipo": tipo, "falhas": falhas, "diferencas_de_versao": diferencas, "contagens": {r: contagem(r) for r in ESPERADAS}, "registro": registro}
    if tipo == "capacidade":
        total, codigo = tempos["total_s"], ler("codigo-rodar.txt")
        tempo = total is not None and (total > LIMITE_S or (total == LIMITE_S and codigo == "143"))
        disco = registro["disco_livre_kb"]
        cheio = min((d for d in (disco["menor"], disco["depois"]) if d is not None), default=DISCO_CHEIO_KB) < DISCO_CHEIO_KB
        recurso = cheio or (numero("mortos-sem-memoria.txt") or 0) > 0 or codigo == "137" or re.search(
            r"No space left on device|out of memory|could not resize shared memory|Cannot allocate memory|terminated by signal 9", servidor + teste + ler("execucao.log"), re.I) or '"OOMKilled":true' in ler("conteiner.json")
        if tempo: saida["leitura"], saida["motivo"] = "nao_cabe", "tempo"
        elif total is None: saida["leitura"], saida["motivo"] = "sem_conclusao", "sem tempo total"
        elif not falhas.keys() & {"3", "4", "5", "6"}: saida["leitura"], saida["motivo"] = "cabe", ""
        elif recurso: saida["leitura"], saida["motivo"] = "nao_cabe", "disco ou memória"
        else: saida["leitura"], saida["motivo"] = "sem_conclusao", "interrompida" if codigo == "143" else "falha por outro motivo"
        veredito = saida["leitura"] + (f" ({saida['motivo']})" if saida["motivo"] else "")
    else:
        saida["leitura"] = "reprova" if falhas else "passa"; veredito = saida["leitura"]
    with open(os.path.join(pasta, "conferencia.json"), "w") as f:
        json.dump(saida, f, ensure_ascii=False, indent=1); f.write("\n")

    print(f"### Semente {registro['semente']}, {registro['linhas']} linhas: {veredito}\n")
    print("Sondas com resto (controles positivos achados):\n\n| Momento | Tabela | Índice | WAL |\n|---|---|---|---|")
    for m in MOMENTOS: print(f"| {m} | " + " | ".join(contagem(f"{m}-{l}") for l in LUGARES) + " |")
    print(f"\nNegativos achados: {sum(n['sondas_com_resto'] for n in neg.values()) if neg else 'sem leitura'}, em {len(neg)} leituras.")
    print("\nTempos (s): " + json.dumps(tempos) + "\n")
    for d in diferencas: print(f"- Versão diferente da referência: {d}")
    for k, v in falhas.items():
        for m in v: print(f"- **Critério {k}:** {m}")
    return 1 if tipo == "reduzida" and falhas else 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
