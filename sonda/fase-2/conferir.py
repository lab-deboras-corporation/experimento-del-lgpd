"""Confere uma execução da fase 2 contra os critérios de validade da régua (a integridade do 1 é do integridade.sh). Só lê arquivos.

  python3 conferir.py PASTA     # sai com 0 só se a execução vale

Situação: vale | nao_vale | parou (não chegou ao fim do ciclo 16). Grava PASTA/conferencia.json e imprime Markdown.
A lista de backups de cada política é escrita aqui de novo, à mão, para não herdar um erro do politicas.py.
"""
import json, os, re, sys
from collections import defaultdict

ULTIMO, PARAM_A_RODADA, LIMITE_S = 16, ["2", "3", "4"], 5.5 * 3600
CLASSES = {"tabela": ["heap", "texto"], "indice": ["hnsw"], "wal": ["heap", "texto"]}          # as assinaturas que cada lugar tem de ter
SEMANAL = {**{n: [0] for n in range(7)}, **{n: [0, 7] for n in range(7, 14)}, **{n: [7, 14] for n in range(14, 17)}}
CAMPOS_RUNNER = ["imagem", "cpus", "cpu", "memoria_kb", "kernel", "docker", "python", "numpy", "imagem_postgres"]
CONFIGURACAO = {"full_page_writes": "on", "wal_compression": "pglz", "wal_level": "logical", "min_wal_size": "2048 MB", "max_wal_size": "4096 MB",
                "checkpoint_timeout": "1800 s", "maintenance_work_mem": "2097152 kB", "shared_buffers": "16384 8kB", "max_parallel_maintenance_workers": "2",
                "archive_mode": "on", "archive_command": "test ! -f /tmp/arquivados/%f && cp %p /tmp/arquivados/%f"}
COMANDO = {"V": "vacuum (verbose, index_cleanup on) doc", "F": "vacuum (full, verbose) doc"}

def backups_esperados(politica, n): return list(range(max(0, n - 6), n + 1)) if politica == "diaria" else SEMANAL[n]
def previsto(politica, pedido): return pedido + 6 if politica == "diaria" else 14
def sondas(l): return set().union(*l["sonda"].values())

def repositorios(leituras, pedido, wal):
    """Por política e por ciclo, quantas sondas estão nos arquivos guardados. `wal`: {parte: ciclo}, só das partes do WAL."""
    r = {}
    for pol in ("diaria", "semanal"):
        ciclos = []
        for n in range(ULTIMO + 1):
            bs = backups_esperados(pol, n); por_backup = {b: {p: sondas(leituras[b, "backup", f"{b:02d}/{p}"]) for p in ("tabela", "indice", "outros")} for b in bs}
            no_wal = set().union(*(sondas(leituras[c, "wal", p]) for p, c in wal.items() if bs[0] < c <= n or (c == bs[0] and p.endswith("durante-o-backup"))))
            decide = no_wal.union(*(x[p] for x in por_backup.values() for p in ("tabela", "indice")))
            depois = [len(x["tabela"]) for b, x in por_backup.items() if b >= pedido]
            ciclos.append({"decide": len(decide), "todos": len(decide.union(*(x["outros"] for x in por_backup.values()))), "wal": sorted(no_wal),
                           "tabela_por_backup": {b: len(x["tabela"]) for b, x in por_backup.items()}, "tabela_depois_da_limpeza": max(depois, default=0)})
        def zera(chave):
            com = [n for n, c in enumerate(ciclos) if c[chave]]; return 0 if not com else com[-1] + 1 if com[-1] < ULTIMO else None
        r[pol] = {"previsto": previsto(pol, pedido), "zera": zera("decide"), "zera_todos": zera("todos"), "ciclos": ciclos}
    return r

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
    metodo, pedido, ciclos = reg.get("metodo", "?"), reg.get("pedido", 0), reg.get("ciclos", [])
    lista = linhas("leituras.jsonl"); leituras = {(l["ciclo"], l["onde"], l["parte"]): l for l in lista}; s2 = {(l["rotulo"], l["assinatura"]): l for l in linhas("sonda2.jsonl")}
    wal = {p: c["ciclo"] for c in ciclos for p in c["partes_do_wal"]}
    falhas = {str(i): [] for i in range(1, 9)}
    def exigir(criterio, condicao, motivo):
        if not condicao: falhas[criterio].append(motivo)

    completa = len(ciclos) == 17                         # terminou o ciclo 16: daqui em diante, o que faltar reprova, e não "parou"

    # 1. imagem
    versao, ext = reg.get("postgres", {}).get("server_version", ""), reg.get("extensoes", {})
    exigir("1", re.match(r"18\.7\b", versao), f"servidor {versao or 'sem versão'}, esperado 18.7"); exigir("1", {"vector", "pg_repack", "pageinspect"} <= ext.keys(), f"extensões: {ext}")

    # 2 a 4. controles, negativos e sondas, nas leituras que existem
    wal_do_ciclo = defaultdict(lambda: {t: defaultdict(set) for t in ("sonda", "controle")})
    for (n, onde, parte), l in leituras.items():
        quem = f"ciclo {n}, {onde}, {parte}"
        exigir("3", not any(l["negativo"].values()), f"{quem}: negativos achados {l['negativo']}")
        tipo = parte.split("/")[-1]
        for t in ("sonda", "controle"):
            for c in CLASSES["wal"]:
                if onde == "wal": wal_do_ciclo[n][t][c] |= set(l[t][c])
        if tipo == "outros" and onde == "backup": exigir("2", l["histograma"][0] >= 0.9 * l["histograma"][1] > 0, f"{quem}: {l['histograma']} textos do histograma")
        lugar = tipo if tipo in ("tabela", "indice") else "wal" if tipo in ("esquecimento", "limpeza") or (tipo == "wal" and n > 0) else None
        # no ciclo 0, o repositório só guarda o WAL escrito durante o backup 0, sem controles: os da releitura vêm da tabela e do índice, exigidos à parte
        for c in CLASSES.get(lugar, []):
            exigir("2", len(l["controle"][c]) == 5, f"{quem}: {len(l['controle'][c])} de 5 controles ({c})")
            if n < pedido and lugar != "wal": exigir("4", len(l["sonda"][c]) == 20, f"{quem}: {len(l['sonda'][c])} de 20 sondas ({c})")
    for c in ciclos:
        for k in CLASSES["wal"]: exigir("2", len(wal_do_ciclo[c["ciclo"]]["controle"][k]) == 5, f"ciclo {c['ciclo']}, WAL: {len(wal_do_ciclo[c['ciclo']]['controle'][k])} de 5 controles ({k})")
    if ciclos:
        for k in CLASSES["wal"]: exigir("4", len(wal_do_ciclo[0]["sonda"][k]) == 20, f"ciclo 0, WAL: {len(wal_do_ciclo[0]['sonda'][k])} de 20 sondas ({k})")

    repos = None
    if completa:
        exigir("8", reg.get("codigo") == 0, f"código do executor: {reg.get('codigo')}")
        esperadas = {(n, "servidor", p) for n in range(17) for p in ("tabela", "indice", "pg_wal")} | {(n, "backup", f"{n:02d}/{p}") for n in range(17) for p in ("tabela", "indice", "outros")}
        esperadas |= {(n, "wal", f"{n:02d}/{p}") for n in range(17) for p in ("escrita", "durante-o-backup") + (("esquecimento", "limpeza") if n == pedido else ())}
        for pol in ("diaria", "semanal"):
            for n in {pedido - 1, previsto(pol, pedido) - 1, previsto(pol, pedido), ULTIMO}:
                esperadas |= {(n, f"repositorio-{pol}", f"{b:02d}/{p}") for b in backups_esperados(pol, n) for p in ("tabela", "indice", "outros")} | {(n, f"repositorio-{pol}", "wal")}
        exigir("8", set(leituras) == esperadas and len(lista) == len(esperadas), f"leituras a menos ou a mais: {sorted(set(leituras) ^ esperadas)[:5]}")
        exigir("8", [c["ciclo"] for c in ciclos] == list(range(17)) and pedido == (reg["semente"] - 1) % 5 + 1, "ciclos fora de ordem ou pedido no ciclo errado")
        # 5. ação completa
        log = ler("limpeza.log"); mortas = re.findall(r"(\d+) are dead but not yet removable" if metodo == "V" else r"^(\d+) dead row versions cannot be removed yet", log, re.M)
        exigir("5", reg.get("linhas_esquecidas") == reg["linhas"] // 100, f"linhas esquecidas: {reg.get('linhas_esquecidas')}")
        exigir("5", log.endswith("LIMPEZA TERMINOU\n") and mortas and set(mortas) == {"0"} and reg.get("comando_limpeza") == COMANDO.get(metodo), f"limpeza: {reg.get('comando_limpeza')}, versões não removíveis {mortas}")
        exigir("5", all(c["verificado"] is True for c in ciclos), "pg_verifybackup reprovou um backup")
        exigir("5", all(c.get("linhas_trafego") == reg["linhas"] // 200 for c in ciclos[1:]), "tráfego incompleto")
        segmentos = sorted(s for c in ciclos for ss in c["partes_do_wal"].values() for s in ss); numero = lambda s: int(s[8:16], 16) * 256 + int(s[16:], 16)
        exigir("5", [numero(s) for s in segmentos] == list(range(numero(segmentos[0]), numero(segmentos[0]) + len(segmentos))) and numero(segmentos[0]) == 1, "falta segmento na sequência do WAL")
        arq = reg.get("arquivamento", {}); exigir("5", arq.get("falhas") == 0 and arq.get("arquivados") == len(segmentos) + 17, f"arquivamento: {arq}, {len(segmentos)} segmentos e 17 históricos")
        exigir("5", reg.get("autovacuum_na_tabela") == 0 and reg.get("slots_de_replicacao") == 0, "autovacuum na tabela ou slot de replicação")
        # 6. políticas, pela conta feita dos números dos ciclos
        inicio, vistos = {c["ciclo"]: c["inicio_do_backup"] for c in ciclos}, []
        for c in ciclos:
            vistos += [s for ss in c["partes_do_wal"].values() for s in ss]
            for pol, tem in c["repositorios"].items():
                bs = backups_esperados(pol, c["ciclo"]); corte = inicio[bs[0]]
                exigir("6", tem["backup"] == [f"{b:02d}" for b in bs], f"ciclo {c['ciclo']}, {pol}: backups {tem['backup']}")
                exigir("6", sorted(a for a in tem["wal"] if "." not in a) == sorted(s for s in vistos if s >= corte), f"ciclo {c['ciclo']}, {pol}: segmentos do WAL")
                exigir("6", sorted(a.split(".")[0] for a in tem["wal"] if "." in a) == sorted(i for n, i in inicio.items() if bs[0] <= n <= c["ciclo"]), f"ciclo {c['ciclo']}, {pol}: históricos .backup")
        if set(leituras) == esperadas:
            repos = repositorios(leituras, pedido, wal)
            # 7. leitor
            for n in range(17):
                for parte, classes in (("tabela", ("heap", "texto")), ("indice", ("hnsw",))):
                    for k in classes:
                        l, x = leituras[n, "servidor", parte], s2.get((f"{n:02d}-{parte}", k), {})
                        exigir("7", (len(l["sonda"][k]), len(l["controle"][k]), l["bytes"]) == (x.get("sondas_com_resto"), x.get("controles_achados"), x.get("bytes_lidos")), f"ciclo {n}, {parte} ({k}): diferente do sonda2.py")
            for (n, onde, parte), l in leituras.items():
                if not onde.startswith("repositorio-"): continue
                pol = onde.split("-")[1]
                if parte == "wal": iguais = sorted(sondas(l)) == repos[pol]["ciclos"][n]["wal"]
                else: iguais = sondas(l) == sondas(leituras[int(parte[:2]), "backup", parte]) and l["bytes"] == leituras[int(parte[:2]), "backup", parte]["bytes"]
                exigir("7", iguais, f"ciclo {n}, {onde}, {parte}: a releitura difere da junção")
        # 8. registro
        faltam = [f"runner.{c}" for c in CAMPOS_RUNNER if not reg.get("runner", {}).get(c)] + [c for c in ("disco_livre_antes_kb", "disco_livre_depois_kb", "histograma", "corte_de_remocao") if not reg.get(c)]
        faltam += [n for n in ("servidor.log", "execucao.log", "imagem.log", "imagem-s.txt", "recursos.tsv") if not ler(n).strip()] + ["entrada_sha256"] * (len(reg.get("entrada_sha256", {})) != 3)
        faltam += [f"tempos.{t}" for t in ["dados", "carga", "indice", "limpeza", "total"] + [f"ciclo_{n:02d}" for n in range(17)] if t not in reg.get("tempos", {})]
        diferentes = {k: reg.get("postgres", {}).get(k) for k, v in CONFIGURACAO.items() if reg.get("postgres", {}).get(k) != v}
        exigir("8", metodo != "V" or re.search(r"^removable cutoff: \d+, which was \d+ XIDs old", log, re.M), "sem o corte de remoção no log do VACUUM")
        exigir("8", not any(l["waldump"] for l in lista if "waldump" in l and l["onde"] != "servidor"), "o pg_waldump não leu até o fim um trecho arquivado")
        exigir("8", not faltam, f"campos ausentes: {faltam}"); exigir("8", not diferentes, f"configuração diferente da régua: {diferentes}")
        exigir("8", sorted(reg.get("opcoes_tabela") or []) == ["autovacuum_enabled=false", "fillfactor=80"], f"opções da tabela: {reg.get('opcoes_tabela')}")
    nao_coube = reg.get("codigo") == 143 and reg.get("tempos", {}).get("total", 0) >= LIMITE_S - 60
    falhas = {k: v for k, v in falhas.items() if v}; para = [f"critério {c}" for c in PARAM_A_RODADA if c in falhas] + ["não coube em 5 h 30 min"] * nao_coube
    situacao = "nao_vale" if any(c in falhas for c in PARAM_A_RODADA) or (completa and falhas) else "vale" if completa else "parou"
    esq = leituras.get((pedido, "wal", f"{pedido:02d}/esquecimento"))
    # a imagem de página vai comprimida: sem ler as imagens, a versão antiga não aparece no WAL. Não é critério da régua; é aviso, publicado
    avisos = ["a leitura das imagens de página não achou os 5 controles no trecho do esquecimento: H3 pode estar subestimada"] if esq and len(esq["formas"]["imagens"]["controle"]["heap"]) < 5 else []
    minimo = [n for (n, onde, parte), l in sorted(leituras.items()) if parte == "pg_wal" and min(len(l["controle"][c]) for c in CLASSES["wal"]) < 5]
    if minimo: avisos.append(f"pg_wal do servidor, ciclos {minimo}: menos de 5 controles, a contagem é um mínimo")
    recursos = [l.split("\t") for l in ler("recursos.tsv").splitlines() if l.count("\t") == 2]
    return {"metodo": metodo, "semente": reg.get("semente"), "linhas": reg.get("linhas"), "pedido": pedido, "situacao": situacao, "para_a_rodada": para, "falhas": falhas, "avisos": avisos,
            "entrada_sha256": reg.get("entrada_sha256"), "esquecimento": len(sondas(esq)) if esq else None, "repositorios": repos,
            "servidor": {p: [len(sondas(leituras[n, "servidor", p])) for n in range(17) if (n, "servidor", p) in leituras] for p in ("tabela", "indice", "pg_wal")},
            "pg_wal_minimo": minimo, "wal_por_parte": {p: len(sondas(leituras[c, "wal", p])) for p, c in sorted(wal.items()) if (c, "wal", p) in leituras}, "histograma": reg.get("histograma"),
            "menor_disco_livre_kb": min((int(r[1]) for r in recursos), default=None), "menor_memoria_disponivel_kb": min((int(r[2]) for r in recursos), default=None), "tempos": reg.get("tempos", {})}

def principal(pasta):
    c = conferir(pasta)
    with open(os.path.join(pasta, "conferencia.json"), "w") as f: json.dump(c, f, ensure_ascii=False, indent=1); f.write("\n")
    print(f"### Método {c['metodo']}, semente {c['semente']}, {c['linhas']} linhas, pedido no ciclo {c['pedido']}: {c['situacao']}\n")
    for pol, r in (c["repositorios"] or {}).items(): print(f"- **{pol}:** previsto {r['previsto']}, zerou em {r['zera']} (com todos os arquivos, {r['zera_todos']}). Sondas por ciclo: {[x['decide'] for x in r['ciclos']]}")
    print(f"- **Trecho do esquecimento:** {c['esquecimento']} de 20\n- **Servidor, por ciclo:** {json.dumps(c['servidor'])}\n\nTempos (s): {json.dumps(c['tempos'])}\n")
    for a in c["avisos"]: print(f"- **Aviso:** {a}")
    for k, v in c["falhas"].items():
        for m in v[:10]: print(f"- **Critério {k}:** {m}")
    if c["para_a_rodada"]:
        print(f"\n**A rodada para:** {', '.join(c['para_a_rodada'])}. Só volta com uma issue \"Decisão:\"."); open(os.path.join(pasta, "PARAR"), "w").close()
    return 0 if c["situacao"] == "vale" else 1

if __name__ == "__main__": sys.exit(principal(sys.argv[1]))
