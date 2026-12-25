"""Confere uma execução da fase 3 contra os critérios de validade da régua (a integridade do 1 é do integridade.sh). Só lê arquivos.

  python3 conferir.py PASTA     # sai com 0 só se a execução vale

Situação: vale | nao_vale | parou (não chegou ao fim da leitura 4). Grava PASTA/conferencia.json e imprime Markdown.
"""
import json, os, re, sys

PARAM_A_RODADA, LIMITE_S = ["2", "3", "4"], 5.5 * 3600
LADOS, PARTES = ("primario", "replica"), ("tabela", "indice", "pg_wal", "outros")
CLASSES = {"tabela": ["heap", "texto"], "indice": ["hnsw"], "pg_wal": ["heap", "texto"], "outros": ["heap", "texto"]}          # as assinaturas que cada lugar tem de ter
CAMPOS_RUNNER = ["imagem", "cpus", "cpu", "memoria_kb", "kernel", "docker", "python", "numpy", "imagem_postgres"]
CONFIGURACAO = {"full_page_writes": "on", "wal_compression": "pglz", "wal_level": "logical", "min_wal_size": "2048 MB", "max_wal_size": "4096 MB",
                "checkpoint_timeout": "1800 s", "maintenance_work_mem": "2097152 kB", "shared_buffers": "16384 8kB", "max_parallel_maintenance_workers": "2",
                "archive_mode": "off", "data_checksums": "on", "hot_standby_feedback": "off", "slots": 0}
VACUUM = "vacuum (verbose, index_cleanup on) doc"
COMANDO = {"S": VACUUM, "C": VACUUM, "F": "vacuum (full, verbose) doc"}
MARCOS = ["redo_do_esquecimento", "antes_do_update", "depois_do_update", "antes_da_limpeza", "depois_da_limpeza"]
ETAPAS = ["dados", "subida", "carga", "indice", "analyze", "assinaturas", "replica", "leitura_1", "esquecimento", "pausa", "limpeza", "leitura_2", "retomada", "leitura_3", "trafego", "leitura_4", "total"]

def momentos_da_imagem(paginas):
    """Em quantas páginas podadas a imagem saiu antes da poda, na poda, na segunda passada ou em nenhuma. Uma página pode entrar em mais de um momento."""
    r = {"paginas": 0, "antes_da_poda": 0, "na_poda": 0, "na_segunda_passada": 0, "em_nenhuma": 0}
    for ordem, n in (paginas or {}).items():
        x = ordem.split(" > "); poda = next(i for i, t in enumerate(x) if t.startswith("PRUNE_VACUUM")); imagem = [t.endswith("+imagem") for t in x]
        r["paginas"] += n; r["antes_da_poda"] += n * any(imagem[:poda]); r["na_poda"] += n * (x[poda] == "PRUNE_VACUUM_SCAN+imagem")
        r["na_segunda_passada"] += n * ("PRUNE_VACUUM_CLEANUP+imagem" in x); r["em_nenhuma"] += n * (not any(imagem))
    return r
def sondas(l): return sorted(set().union(*l["sonda"].values()))

def conferir(pasta):
    def ler(nome):
        p = os.path.join(pasta, nome); return open(p, errors="replace").read() if os.path.exists(p) else ""
    def linhas(nome):
        r = []
        for l in ler(nome).splitlines():
            try: r.append(json.loads(l))
            except json.JSONDecodeError: pass           # linha cortada: conta como leitura ausente
        return r
    try: reg = json.loads(ler("registro.json") or "{}")
    except json.JSONDecodeError: reg = {}
    celula, pontos = reg.get("celula", "?"), reg.get("leituras", [])
    lista = linhas("leituras.jsonl"); leituras = {(l["leitura"], l["lado"], l["parte"]): l for l in lista}; s2 = {(l["rotulo"], l["assinatura"]): l for l in linhas("sonda2.jsonl")}
    falhas = {str(i): [] for i in range(1, 10)}
    def exigir(criterio, condicao, motivo):
        if not condicao: falhas[criterio].append(motivo)
    completa = len(pontos) == 4                          # terminou a leitura 4: daqui em diante, o que faltar reprova, e não "parou"
    postgres = reg.get("postgres") or {}

    # 1. imagem
    versoes = [(postgres.get(lado) or {}).get("server_version", "") for lado in LADOS]; ext = reg.get("extensoes", {})
    exigir("1", re.match(r"18\.7\b", versoes[0]) and versoes[0] == versoes[1], f"servidores {versoes}, esperado 18.7 nos dois"); exigir("1", {"vector", "pg_repack", "pageinspect"} <= ext.keys(), f"extensões: {ext}")

    # 2 a 4. controles, negativos e sondas, nas leituras que existem
    for (n, lado, parte), l in leituras.items():
        quem = f"leitura {n}, {lado}, {parte}"
        exigir("3", not any(l["negativo"].values()), f"{quem}: negativos achados {l['negativo']}")
        for c in CLASSES[parte]:
            exigir("2", len(l["controle"][c]) == 5, f"{quem}: {len(l['controle'][c])} de 5 controles ({c})")
            if n == 1 and parte in ("tabela", "indice"): exigir("4", len(l["sonda"][c]) == 20, f"{quem}: {len(l['sonda'][c])} de 20 sondas ({c})")

    if completa:
        m, trecho = reg.get("marcos", {}), reg.get("trecho", {})
        # 5. ação completa
        log = ler("limpeza.log"); mortas = re.findall(r"^(\d+) dead row versions cannot be removed yet" if celula == "F" else r"(\d+) are dead but not yet removable", log, re.M)
        exigir("5", reg.get("linhas_esquecidas") == reg["linhas"] // 100, f"linhas esquecidas: {reg.get('linhas_esquecidas')}")
        exigir("5", log.endswith("LIMPEZA TERMINOU\n") and mortas and set(mortas) == {"0"} and reg.get("comando_limpeza") == COMANDO.get(celula), f"limpeza: {reg.get('comando_limpeza')}, versões não removíveis {mortas}")
        exigir("5", reg.get("linhas_trafego") == reg["linhas"] // 10, f"linhas de tráfego: {reg.get('linhas_trafego')}")
        # 6. fator, pelo WAL do trecho. As passadas e os UPDATE vistos provam que o trecho foi lido
        redos, passadas = trecho.get("checkpoint_redo"), trecho.get("passadas", {}); scan, cleanup = passadas.get("PRUNE_VACUUM_SCAN", {}), passadas.get("PRUNE_VACUUM_CLEANUP", {})
        exigir("6", "erro" not in trecho, f"leitura do trecho com erro: {trecho.get('erro')}")
        exigir("6", trecho.get("updates_na_tabela", 0) >= reg["linhas"] // 100, f"UPDATE vistos no trecho: {trecho.get('updates_na_tabela')}")
        if celula in "SC": exigir("6", scan.get("registros") and cleanup.get("registros"), f"as duas passadas do VACUUM não aparecem no trecho: {passadas}")
        if celula == "C": exigir("6", len(redos or []) == 1 and (scan.get("ultimo") or redos[0]) < redos[0] < (cleanup.get("primeiro") or 0), f"checkpoint fora do meio da limpeza: {redos}, {passadas}")
        else: exigir("6", redos == [], f"checkpoint no trecho: {redos}")
        # 7. réplica no estado certo
        exigir("7", [p["leitura"] for p in pontos] == [1, 2, 3, 4] and all(k in m for k in MARCOS), "leituras fora de ordem ou posição ausente")
        for p in pontos if all(k in m for k in MARCOS) else []:
            n, quem = p["leitura"], f"leitura {p['leitura']}"; pausada = n == 2
            for e in (p["antes"], p["depois"]):
                exigir("7", e["streaming"] == ["streaming"] and e["em_recuperacao"] is True and e["conflitos"] == 0, f"{quem}: {e}")
                exigir("7", e["pausa"] == ("paused" if pausada else "not paused"), f"{quem}: {e['pausa']}")
                exigir("7", (e["recebida"] or 0) >= p["primario"], f"{quem}: recebida até {e['recebida']}, primário em {p['primario']}")
                exigir("7", m["depois_do_update"] <= e["aplicada"] <= m["antes_da_limpeza"] if pausada else e["aplicada"] >= p["primario"], f"{quem}: aplicada até {e['aplicada']}, primário em {p['primario']}")
            esperado = m["redo_do_esquecimento"] if pausada else p["redo_primario"]
            exigir("7", p["redo_replica_antes"] < p["redo_replica"] == esperado, f"{quem}: redo da réplica de {p['redo_replica_antes']} para {p['redo_replica']}, esperado {esperado}")
        # 8. leitor conferido
        for n in range(1, 5):
            for lado in LADOS:
                for parte in ("tabela", "indice"):
                    for k in CLASSES[parte]:
                        l, x = leituras.get((n, lado, parte)), s2.get((f"{n}-{lado}-{parte}", k), {})
                        exigir("8", l and (len(l["sonda"][k]), len(l["controle"][k]), l["bytes"]) == (x.get("sondas_com_resto"), x.get("controles_achados"), x.get("bytes_lidos")), f"leitura {n}, {lado}, {parte} ({k}): diferente do sonda2.py")
        # 9. registro
        esperadas = {(n, lado, p) for n in range(1, 5) for lado in LADOS for p in PARTES}
        exigir("9", reg.get("codigo") == 0, f"código do executor: {reg.get('codigo')}")
        exigir("9", set(leituras) == esperadas and len(lista) == len(esperadas), f"leituras a menos ou a mais: {sorted(set(leituras) ^ esperadas)[:5]}")
        exigir("9", all(l["bytes"] == l["listados"] for l in lista if l["parte"] in ("tabela", "indice")), "arquivo mudou de tamanho durante a leitura: posições sem valor")
        faltam = [f"runner.{c}" for c in CAMPOS_RUNNER if not reg.get("runner", {}).get(c)] + [c for c in ("disco_livre_antes_kb", "disco_livre_depois_kb", "histograma", "corte_de_remocao", "segundos_ate_aplicar_a_limpeza") if reg.get(c) is None]
        faltam += [n for n in ("servidor.log", "replica.log", "execucao.log", "imagem.log", "imagem-s.txt", "recursos.tsv", "wal-trecho.txt", "wal-limpeza.txt") if not ler(n).strip()] + ["entrada_sha256"] * (len(reg.get("entrada_sha256", {})) != 3)
        faltam += [f"tempos.{t}" for t in ETAPAS if t not in reg.get("tempos", {})] + ["checkpoints"] * (set(reg.get("checkpoints", {})) != {"antes_do_esquecimento", "antes_da_limpeza", "depois_da_limpeza"})
        exigir("9", not faltam, f"campos ausentes: {faltam}")
        for lado in LADOS:
            diferentes = {k: (postgres.get(lado) or {}).get(k) for k, v in CONFIGURACAO.items() if (postgres.get(lado) or {}).get(k) != v}
            exigir("9", not diferentes, f"configuração do {lado} diferente da régua: {diferentes}")
        exigir("9", reg.get("autovacuum_na_tabela") == 0 and reg.get("slots_no_fim") == {"primario": 0, "replica": 0}, "autovacuum na tabela ou slot de replicação")
        exigir("9", celula == "F" or re.search(r"^removable cutoff: \d+, which was \d+ XIDs old", log, re.M), "sem o corte de remoção no log do VACUUM")
        for lado in LADOS:
            p = postgres.get(lado) or {}; exigir("9", sorted(p.get("opcoes_tabela") or []) == ["autovacuum_enabled=false", "fillfactor=80"] and p.get("extensoes") == ext, f"{lado}: opções da tabela {p.get('opcoes_tabela')}, extensões {p.get('extensoes')}")
    nao_coube = reg.get("codigo") == 143 and reg.get("tempos", {}).get("total", 0) >= LIMITE_S - 60
    falhas = {k: v for k, v in falhas.items() if v}; para = [f"critério {c}" for c in PARAM_A_RODADA if c in falhas] + ["não coube em 5 h 30 min"] * nao_coube
    situacao = "nao_vale" if any(c in falhas for c in PARAM_A_RODADA) or (completa and falhas) else "vale" if completa else "parou"
    # as mesmas cópias, no mesmo arquivo e na mesma posição, dos dois lados (publicado ao lado de H2 e H3)
    copias = lambda n, lado: sorted(map(tuple, leituras[n, lado, "tabela"]["copias"]))
    iguais = {n: copias(n, "primario") == copias(n, "replica") for n in range(1, 5) if all((n, lado, "tabela") in leituras for lado in LADOS)}
    recursos = [l.split("\t") for l in ler("recursos.tsv").splitlines() if l.count("\t") == 2]
    return {"celula": celula, "semente": reg.get("semente"), "linhas": reg.get("linhas"), "situacao": situacao, "para_a_rodada": para, "falhas": falhas, "entrada_sha256": reg.get("entrada_sha256"),
            "sondas": {str(n): {lado: {p: sondas(leituras[n, lado, p]) for p in PARTES if (n, lado, p) in leituras} for lado in LADOS} for n in range(1, 5)},
            "mesmas_posicoes_na_tabela": iguais, "imagem_das_paginas_podadas": momentos_da_imagem(reg.get("trecho", {}).get("paginas_podadas")),
            **{f"imagens_{nome}": {k: v[campo] for k, v in reg.get("trecho", {}).get("tipos", {}).items() if v[campo]} for nome, campo in (("no_trecho", "imagens"), ("da_limpeza", "imagens_da_limpeza"))},
            "segundos_ate_aplicar_a_limpeza": reg.get("segundos_ate_aplicar_a_limpeza"), "histograma": reg.get("histograma"), "arquivos_sumidos": reg.get("arquivos_sumidos", []),
            "menor_disco_livre_kb": min((int(r[1]) for r in recursos), default=None), "menor_memoria_disponivel_kb": min((int(r[2]) for r in recursos), default=None), "tempos": reg.get("tempos", {})}

def principal(pasta):
    c = conferir(pasta)
    with open(os.path.join(pasta, "conferencia.json"), "w") as f: json.dump(c, f, ensure_ascii=False, indent=1); f.write("\n")
    print(f"### Célula {c['celula']}, semente {c['semente']}, {c['linhas']} linhas: {c['situacao']}\n\n| Leitura | Lado | " + " | ".join(PARTES) + " |\n|---|---|" + "---|" * len(PARTES))
    for n, lados in c["sondas"].items():
        for lado, ps in lados.items(): print(f"| {n} | {lado} | " + " | ".join(str(len(ps[p])) if p in ps else "-" for p in PARTES) + " |")
    print(f"\nMesmas posições na tabela, por leitura: {c['mesmas_posicoes_na_tabela']}. Imagem das páginas podadas: {c['imagem_das_paginas_podadas']}\n\nTempos (s): {json.dumps(c['tempos'])}\n")
    for k, v in c["falhas"].items():
        for x in v[:10]: print(f"- **Critério {k}:** {x}")
    if c["para_a_rodada"]:
        print(f"\n**A rodada para:** {', '.join(c['para_a_rodada'])}. Só volta com uma issue \"Decisão:\"."); open(os.path.join(pasta, "PARAR"), "w").close()
    return 0 if c["situacao"] == "vale" else 1

if __name__ == "__main__": sys.exit(principal(sys.argv[1]))
