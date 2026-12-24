"""Confere uma execução da fase 1 contra os critérios de validade da régua (a parte de integridade do 1 é do integridade.sh). Só lê arquivos.

  python3 conferir.py PASTA     # sai com 0 só se a execução vale

Situação: vale | nao_vale | parou (não chegou à leitura da tabela depois do VACUUM). Grava PASTA/conferencia.json e imprime Markdown.
"""
import hashlib, json, os, re, sys

MOMENTOS = ["antes", "depois-update", "depois-vacuum"]
PARAM_A_RODADA = ["2", "3", "4"]                      # se um destes falha, a rodada para
CAMPOS_RUNNER = ["imagem", "cpus", "cpu", "memoria_kb", "kernel", "docker", "python", "numpy", "imagem_postgres"]
CAMPOS_PG = ["server_version", "full_page_writes", "wal_compression", "wal_level", "min_wal_size", "max_wal_size", "checkpoint_timeout",
             "shared_buffers", "maintenance_work_mem", "max_parallel_maintenance_workers"]
CONFIGURACAO = {"full_page_writes": "on", "wal_compression": "pglz", "wal_level": "logical", "min_wal_size": "2048 MB", "max_wal_size": "4096 MB",
                "checkpoint_timeout": "1800 s", "maintenance_work_mem": "2097152 kB", "shared_buffers": "16384 8kB", "max_parallel_maintenance_workers": "2"}
LIMITE_S = 5.5 * 3600
PASSOS = ["dados", "subida", "carga", "indice", "analyze", "assinaturas", "leitura_antes", "esquecimento", "leitura_depois_update", "previsao",
          "vacuum", "leitura_depois_vacuum", "conferencia_paginas", "total"]

def conferir(pasta):
    def ler(nome):
        p = os.path.join(pasta, nome)
        return open(p, errors="replace").read() if os.path.exists(p) else ""
    def dado(nome):
        try: return json.loads(ler(nome) or "{}")
        except json.JSONDecodeError: return {}
    def leituras(nome):
        ls = []
        for l in ler(nome).splitlines():
            try: ls.append(json.loads(l))
            except json.JSONDecodeError: pass       # linha cortada: conta como leitura ausente
        return {(l["rotulo"], l["assinatura"]): l for l in ls}, [(l["rotulo"], l["assinatura"]) for l in ls]
    reg, previsao, paginas = dado("registro.json"), dado("previsao.json"), dado("paginas-depois.json")
    (pos, ordem), (neg, ordem_neg) = leituras("sondas.jsonl"), leituras("negativos.jsonl")
    celula, linhas = reg.get("celula", "?"), reg.get("linhas", 0)
    marca, vacuum_antes = celula in ("B", "D"), celula in ("C", "D")
    por_tabela = ["heap", "texto"] if marca else ["heap"]
    esperadas = [(f"{m}-{l}", a) for m in MOMENTOS for l, as_ in (("tabela", por_tabela), ("indice", ["hnsw"])) for a in as_]
    esperadas_neg = [(f"{m}-{l}", a) for m in MOMENTOS for l, a in (("tabela", "heap"), ("indice", "hnsw"))]
    completa = ordem == esperadas and ordem_neg == esperadas_neg
    falhas = {str(i): [] for i in range(1, 9)}
    def exigir(criterio, condicao, motivo):
        if not condicao: falhas[criterio].append(motivo)

    # 1. imagem
    versao, ext = reg.get("postgres", {}).get("server_version", ""), reg.get("extensoes", {})
    exigir("1", re.match(r"18\.7\b", versao), f"servidor {versao or 'sem versão'}, esperado 18.7")
    exigir("1", {"vector", "pg_repack", "pageinspect"} <= ext.keys(), f"extensões: {ext}")
    # 2 a 4. controles e sondas, nas leituras que existem
    for k, l in pos.items():
        exigir("2", l["controles_achados"] == l["de_controles"] == 5, f"{k}: {l['controles_achados']} de 5 controles")
        if k[0].startswith("antes"): exigir("4", l["sondas_com_resto"] == l["de_sondas"] == 20, f"{k}: {l['sondas_com_resto']} de 20 sondas")
    for k, l in neg.items():
        exigir("3", l["de_sondas"] == 20 and l["sondas_com_resto"] == 0, f"{k}: {l['sondas_com_resto']} de {l['de_sondas']} negativos achados")
        exigir("3", l["controles_achados"] == l["de_controles"] == 5, f"{k}: {l['controles_achados']} de 5 controles na leitura negativa")
        exigir("3", l["bytes_lidos"] == pos.get(k, {}).get("bytes_lidos", 0) > 0, f"{k}: a leitura negativa não leu o mesmo que a principal")
    nao_coube = reg.get("codigo") == 143 and reg.get("tempos", {}).get("total", 0) >= LIMITE_S - 60
    para = [f"critério {c}" for c in PARAM_A_RODADA if falhas[c]] + ["não coube em 5 h 30 min"] * nao_coube
    resto_lido = ("depois-vacuum-tabela", "heap") in pos
    exigir("8", completa or not resto_lido, "parou depois de ler o resto na tabela: faltam leituras")
    if completa:
        # 5. tratamento
        antes, fim = reg.get("contadores_antes_do_esquecimento"), reg.get("contadores_no_fim")
        exigir("5", antes == {"vacuum": int(vacuum_antes), "autovacuum": 0}, f"VACUUM antes do esquecimento: {antes}")
        exigir("5", fim == {"vacuum": int(vacuum_antes) + 1, "autovacuum": 0}, f"VACUUM no fim: {fim}")
        exigir("5", reg.get("linhas_marcadas") == (25 if marca else None), f"linhas marcadas: {reg.get('linhas_marcadas')}")
        # 6. ação completa
        log = ler("vacuum.log")
        exigir("6", reg.get("linhas_esquecidas") == linhas // 100, f"linhas esquecidas: {reg.get('linhas_esquecidas')}")
        exigir("6", log.splitlines()[-1:] == ["VACUUM"], "o VACUUM não terminou")
        presas = re.findall(r"^tuples: \d+ removed, \d+ remain, (\d+) are dead but not yet removable", log, re.M)     # a tabela e a TOAST
        exigir("6", 'finished vacuuming "postgres.public.doc"' in log and presas and set(presas) == {"0"}, f"versões mortas não removíveis: {presas}")
        exigir("6", reg.get("codigo") == 0, f"código do executor: {reg.get('codigo')}")
        # 7. páginas
        for m, d in (("depois-update", previsao), ("depois-vacuum", paginas)):
            copias = [c[0] for c in d.get("copias", [])]; bytes_ = pos[f"{m}-tabela", "heap"]
            sondas = [c for c in copias if c.startswith("sonda")]
            exigir("7", len(sondas) == bytes_["sondas_copias"] and len(set(sondas)) == bytes_["sondas_com_resto"], f"{m}: {len(sondas)} cópias nas páginas, {bytes_['sondas_copias']} na sonda de bytes")
            exigir("7", len({c for c in copias if c.startswith("controle")}) == 5, f"{m}: controles nas páginas")
        exigir("7", len(paginas.get("conferidas", [])) == len(previsao.get("previstas", [])) > 0, "nem toda cópia prevista foi conferida")
        exigir("7", all(reg.get("tamanhos_bytes", {}).get(m, {}).get("toast") == 0 for m in MOMENTOS), "a área TOAST não está vazia")
        # 8. registro
        faltam = [f"runner.{c}" for c in CAMPOS_RUNNER if not reg.get("runner", {}).get(c)] + [f"postgres.{c}" for c in CAMPOS_PG if not reg.get("postgres", {}).get(c)]
        faltam += [f"tempos.{c}" for c in PASSOS if c not in reg.get("tempos", {})]
        faltam += [c for c in ("opcoes_tabela", "opcoes_vacuum", "tamanhos_bytes", "disco_livre_antes_kb", "disco_livre_depois_kb") if not reg.get(c)]
        faltam += [c for c in ("slots_de_replicacao", "outras_transacoes_abertas") if reg.get(c) is None]
        faltam += [n for n in ("servidor.log", "execucao.log", "imagem.log", "imagem-s.txt", "recursos.tsv") if not ler(n).strip()]
        if len(reg.get("entrada_sha256", {})) != 3: faltam.append("entrada_sha256")
        exigir("8", not faltam, f"campos ausentes: {faltam}")
        exigir("8", re.search(r"^removable cutoff: \d+, which was \d+ XIDs old", log, re.M), "sem o corte de remoção")
        diferentes = {k: reg.get("postgres", {}).get(k) for k, v in CONFIGURACAO.items() if reg.get("postgres", {}).get(k) != v}
        exigir("8", not diferentes, f"configuração diferente da régua: {diferentes}")
        exigir("8", sorted(reg.get("opcoes_tabela") or []) == ["autovacuum_enabled=false", "fillfactor=80"], f"opções da tabela: {reg.get('opcoes_tabela')}")
        soma = hashlib.sha256(ler("previsao.json").encode()).hexdigest()
        exigir("8", soma == reg.get("previsao_sha256") and soma in ler("execucao.log"), "o SHA-256 da previsão não é o impresso antes do VACUUM")
    falhas = {k: v for k, v in falhas.items() if v}
    situacao = "nao_vale" if any(c in falhas for c in PARAM_A_RODADA) or (resto_lido and falhas) else "vale" if completa else "parou"
    recursos = [l.split("\t") for l in ler("recursos.tsv").splitlines() if l.count("\t") == 2]
    return {"celula": celula, "semente": reg.get("semente"), "linhas": linhas, "situacao": situacao, "para_a_rodada": para, "entrada_sha256": reg.get("entrada_sha256"), "falhas": falhas,
            "sondas_com_resto": {f"{r} {a}": l["sondas_com_resto"] for (r, a), l in pos.items()}, "copias": {f"{r} {a}": l["sondas_copias"] for (r, a), l in pos.items()},
            "menor_disco_livre_kb": min((int(r[1]) for r in recursos), default=None), "menor_memoria_disponivel_kb": min((int(r[2]) for r in recursos), default=None),
            "tempos": reg.get("tempos", {})}

def principal(pasta):
    c = conferir(pasta)
    with open(os.path.join(pasta, "conferencia.json"), "w") as f: json.dump(c, f, ensure_ascii=False, indent=1); f.write("\n")
    print(f"### Célula {c['celula']}, semente {c['semente']}, {c['linhas']} linhas: {c['situacao']}\n\n| Leitura | Sondas com resto, de 20 | Cópias |\n|---|---|---|")
    for k, v in c["sondas_com_resto"].items(): print(f"| {k} | {v} | {c['copias'][k]} |")
    print("\nTempos (s): " + json.dumps(c["tempos"]) + "\n")
    for k, v in c["falhas"].items():
        for m in v: print(f"- **Critério {k}:** {m}")
    if c["para_a_rodada"]: 
        print(f"\n**A rodada para:** {', '.join(c['para_a_rodada'])}. Só volta com uma issue \"Decisão:\".")
        open(os.path.join(pasta, "PARAR"), "w").close()
    return 0 if c["situacao"] == "vale" else 1

if __name__ == "__main__": sys.exit(principal(sys.argv[1]))
