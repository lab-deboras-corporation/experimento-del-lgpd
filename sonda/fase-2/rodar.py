"""Uma execução da fase 2: 17 ciclos de escrita, backup, arquivamento e expurgo, com um pedido de esquecimento no meio.

  python3 rodar.py METODO SEMENTE LINHAS SAIDA IMAGEM      # METODO: V (VACUUM) ou F (VACUUM FULL), da régua em publico/regua.md

Reaproveita da fase 1 os dados, a carga e o registro do ambiente. Não imprime contagem de resto. Quem confere é o conferir.py.
"""
import json, os, re, shutil, signal, subprocess, sys, threading, time
import numpy as np, psycopg

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.join(AQUI, "../fase-1"))
import importlib.util
import gerar, leitor
from politicas import POLITICAS, ULTIMO, guardar, pedido_da_semente, previsto, recebe

def _fase1():
    spec = importlib.util.spec_from_file_location("rodar_fase1", os.path.join(AQUI, "../fase-1/rodar.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
f1 = _fase1()

METODOS = {"V": "vacuum (verbose, index_cleanup on) doc", "F": "vacuum (full, verbose) doc"}
SEGMENTO, CLASSES = re.compile(r"[0-9A-F]{24}"), ("heap", "hnsw", "texto")      # heap: vetor; hnsw: vetor normalizado
ARQ, REPO, NOVO = "/tmp/arquivados", "/tmp/repositorio", "/tmp/novo"
CONFIGURACAO = f1.CONFIGURACAO | {"archive_mode": "on", "archive_command": f"test ! -f {ARQ}/%f && cp %p {ARQ}/%f"}

class Execucao(f1.Execucao):
    def __init__(self, metodo, semente, linhas, saida, imagem):
        super().__init__("A", semente, linhas, saida, imagem)
        self.metodo, self.pedido = metodo, pedido_da_semente(semente); del self.reg["celula"], self.reg["leituras_paginas"]
        self.reg |= {"metodo": metodo, "pedido": self.pedido, "comando_limpeza": METODOS[metodo], "ciclos": []}
        self.feitos = {}                # ciclo -> {"inicio": segmento, "relacoes": {parte: arquivos}}

    # ---- apoio
    def sh(self, comando, entrada=""):
        r = subprocess.run(["docker", "exec", "-i", f1.CONT, "bash", "-c", "set -eo pipefail; " + comando], input=entrada, capture_output=True, text=True)
        if r.returncode: raise RuntimeError(f"falhou no contêiner: {comando[:200]}\n{r.stderr[-500:]}")
        return r.stdout.strip()
    def fluxo(self, comando): return subprocess.Popen(["docker", "exec", f1.CONT, "bash", "-c", "set -eo pipefail; " + comando], stdout=subprocess.PIPE)
    def anotar(self, nome, linha):
        with open(f"{self.saida}/{nome}", "a") as f: f.write(json.dumps(linha, ensure_ascii=False) + "\n")

    # ---- preparação
    def subir(self):
        opcoes = " ".join(f"-c {k}='{v}'" for k, v in CONFIGURACAO.items())
        f1.saida_de("docker", "run", "-d", "--name", f1.CONT, "--shm-size=2g", "-e", "PGDATA=/tmp/pgdata", "-p", f"127.0.0.1:{f1.PORTA}:5432", self.imagem, "bash", "-c",
            f"mkdir -p {ARQ} {NOVO} {REPO}/{{diaria,semanal}}/{{backup,wal}} && initdb -U postgres -E UTF8 --locale=C --auth=trust >/dev/null && "
            f'echo "host all all all trust" >> "$PGDATA/pg_hba.conf" && exec postgres -c listen_addresses="*" -c unix_socket_directories=/tmp {opcoes}')
        for _ in range(60):
            try: self.bd = psycopg.connect(f"host=127.0.0.1 port={f1.PORTA} user=postgres dbname=postgres", autocommit=True); break
            except psycopg.OperationalError: time.sleep(1)
        for e in ("vector", "pg_repack", "pageinspect"): self.bd.execute(f"create extension {e}")
    def carga(self):
        super().carga()
        self.esquecer_ids = open(self.sondas + ".ids").read().split(); marcados = set(self.esquecer_ids) | set(self.alvos()); fora, self.textos_esquecidos = [], []
        i = 0
        for ids, textos, _ in gerar.linhas(self.semente, self.n):
            for u, t in zip(ids, textos):
                if u not in marcados: fora.append(i)
                elif u not in self.textos: self.textos_esquecidos.append(t)
                i += 1
        s = json.load(open(self.sondas)); self.controles = [x["id"] for x in s["controles"]]
        self.textos_esquecidos += [self.textos[x["id"]] for x in s["sondas"]]; self.sorteaveis = np.array(fora)
    def registrar_postgres(self):
        super().registrar_postgres(); del self.reg["opcoes_vacuum"]
        self.reg["postgres"] |= dict(self.sql("select name, setting from pg_settings where name in ('archive_mode', 'archive_command')"))
    def assinaturas(self):
        """{(tipo, número, classe): bytes} das sondas, dos controles e dos negativos; e os textos que o ANALYZE guardou."""
        a = (self.alvos(),)
        self.sonda2("normalizadas", self.sondas, entrada="\n".join(l[0] for l in self.sql("select id::text || '|' || l2_normalize(v)::text from doc where id = any(%s::uuid[])", a)))
        self.sonda2("extras", self.sondas, entrada="\n".join(l[0] for l in self.sql("select id::text || '|' || encode(convert_to(right(texto, 32), 'UTF8'), 'hex') || '|' from doc where id = any(%s::uuid[])", a)))
        s = json.load(open(self.sondas)); ids, textos, x = next(gerar.linhas(f1.SEMENTE_NEGATIVA, 20))
        normais = dict(self.sql("select id, l2_normalize(v::halfvec(512))::text from unnest(%s::text[], %s::text[]) as t(id, v)", (ids, [gerar.literal(v) for v in x])))
        negativos = [{"heap": v.tobytes()[400:464].hex(), "hnsw": np.array(json.loads(normais[u]), "<f2").tobytes()[400:464].hex(), "texto": t[-32:].encode().hex()}
                     for u, t, v in zip(ids, textos, x)]
        self.padroes = {(tipo, i, c): bytes.fromhex(p[c]) for tipo, ps in (("sonda", s["sondas"]), ("controle", s["controles"]), ("negativo", negativos))
                        for i, p in enumerate(ps, 1) for c in CLASSES}
        guardados = self.sql("select histogram_bounds::text::text[] from pg_stats where tablename = 'doc' and attname = 'texto'")[0][0]
        esquecidos = set(self.textos_esquecidos); self.reg["histograma"] = {"textos": len(guardados), "de_esquecidos": sum(t in esquecidos for t in guardados)}
        self.historico = {("histograma", i, "texto"): t[-32:].encode() for i, t in enumerate((t for t in guardados if t not in esquecidos), 1)}

    # ---- leitura
    def ler(self, ciclo, onde, parte, fluxos, historico=False, nomes=None, **extras):
        """Uma linha em leituras.jsonl: a união dos `fluxos` {forma: (processo, transformar)} e, se houver mais de uma forma, cada uma."""
        por_forma, lidos, arquivos = {}, 0, set()
        for forma, (processo, transformar) in fluxos.items():
            with processo: achados, n = leitor.procurar(transformar(processo.stdout), self.padroes | (self.historico if historico else {}))
            if processo.returncode: raise RuntimeError(f"a leitura falhou: ciclo {ciclo}, {onde}, {parte}, {forma}")
            por_forma[forma] = achados.keys(); lidos += n
            if nomes: arquivos |= {nomes(p) for k, ps in achados.items() if k[0] == "sonda" for p in ps}
        def contar(achados): return {tipo: {c: sorted(i for t, i, k in achados if (t, k) == (tipo, c)) for c in CLASSES} for tipo in ("sonda", "controle", "negativo")}
        todos = set().union(*por_forma.values()); linha = {"ciclo": ciclo, "onde": onde, "parte": parte, "bytes": lidos, **contar(todos), **extras}
        if len(por_forma) > 1: linha["formas"] = {f: contar(a) for f, a in por_forma.items()}
        if historico: linha["histograma"] = [sum(t == "histograma" for t, _, _ in todos), len(self.historico)]
        if arquivos: linha["arquivos"] = sorted(arquivos)
        self.anotar("leituras.jsonl", linha)
    def listar(self, pasta):
        """[(caminho, tamanho)] dos arquivos não vazios, com os segmentos de 1 GB de cada relação em ordem."""
        achados = [l.split("\t") for l in self.sh(f"cd {pasta} && find . -type f -size +0 -printf '%P\\t%s\\n'").splitlines()]
        return sorted(((c, int(t)) for c, t in achados), key=lambda x: [int(p) if p.isdigit() else -1 for p in re.split(r"(\d+)", x[0])[1::2]] + [0])
    def cat(self, pasta, caminhos):
        self.sh("cat > /tmp/lista", "\0".join(caminhos)); return self.fluxo(f"cd {pasta} && xargs -0 cat < /tmp/lista")
    def partes_do_backup(self):
        """O arquivo de cada relação, para separar um diretório de dados em tabela (com a TOAST), índice e outros."""
        arquivo = lambda r: self.sql("select pg_relation_filepath(%s::regclass)", (r,))[0][0]
        toast = self.sql("select reltoastrelid::regclass::text from pg_class where oid = 'doc'::regclass")[0][0]
        return {"tabela": [arquivo("doc"), arquivo(toast)], "indice": [arquivo("doc_hnsw")]}
    def separar(self, pasta, relacoes):
        partes = {"tabela": [], "indice": [], "outros": []}
        for caminho, tamanho in self.listar(pasta):
            base = re.sub(r"(_[a-z]+)?(\.\d+)?$", "", caminho)
            partes[next((p for p, rs in relacoes.items() if base in rs), "outros")].append((caminho, tamanho))
        return partes
    def ler_arquivos(self, ciclo, onde, parte, pasta, arquivos, **k):
        limites = np.cumsum([t for _, t in arquivos]); nomes = lambda p: arquivos[int(np.searchsorted(limites, p, "right"))][0]
        self.ler(ciclo, onde, parte, {"arquivos": (self.cat(pasta, [c for c, _ in arquivos]), lambda f: f)}, nomes=nomes, **k)
    def ler_backup(self, ciclo, onde, numero, pasta):
        for parte, arquivos in self.separar(pasta, self.feitos[numero]["relacoes"]).items():
            self.ler_arquivos(ciclo, onde, f"{numero:02d}/{parte}", pasta, arquivos, historico=parte == "outros")
    def ler_wal(self, ciclo, onde, parte, pasta, segmentos, validos=None):
        """Os segmentos sem cabeçalhos de página e, à parte, as imagens de página que o pg_waldump descomprime."""
        validos = validos or segmentos
        # no servidor, o pg_waldump sai com erro ao chegar ao fim do WAL escrito: vale o que ele extraiu até ali, e a mensagem fica no registro
        tolerar = " 2>&1 || true" if onde == "servidor" else ""
        aviso = self.sh(f"rm -rf /tmp/imagens; pg_waldump -q -p {pasta} --save-fullpage=/tmp/imagens {validos[0]} {validos[-1]}{tolerar}")
        self.ler(ciclo, onde, parte, {"segmentos": (self.cat(pasta, segmentos), leitor.SemCabecalhos),
                                      "imagens": (self.fluxo("find /tmp/imagens -type f -print0 | sort -z | xargs -0 -r cat"), lambda f: f)}, waldump=aviso[-300:])
    def ler_servidor(self, ciclo):
        self.bd.execute("checkpoint"); partes = self.separar("$PGDATA", self.partes_do_backup())
        for parte, classes in (("tabela", "heap,texto"), ("indice", "hnsw")):
            self.ler_arquivos(ciclo, "servidor", parte, "$PGDATA", partes[parte])
            with self.cat("$PGDATA", [c for c, _ in partes[parte]]) as c:
                r = subprocess.run([sys.executable, "-I", f1.SONDA, "procurar", self.sondas, classes, f"{ciclo:02d}-{parte}", "-"], stdin=c.stdout, capture_output=True, text=True, check=True)
            if c.returncode: raise RuntimeError(f"a leitura do sonda2.py falhou: ciclo {ciclo}, {parte}")
            for l in r.stdout.splitlines(): self.anotar("sonda2.jsonl", json.loads(l))
        atual = self.sql("select pg_walfile_name(pg_current_wal_insert_lsn())")[0][0]
        segmentos = [s for s in self.sh("ls $PGDATA/pg_wal").split() if SEGMENTO.fullmatch(s)]
        self.ler_wal(ciclo, "servidor", "pg_wal", "$PGDATA/pg_wal", segmentos, [s for s in segmentos if s <= atual])

    # ---- os passos de um ciclo
    def regravar_controles(self): self.bd.execute("update doc set texto = texto where id = any(%s::uuid[])", (self.controles,))
    def fechar_segmento(self): return self.sql("select pg_walfile_name(pg_switch_wal())")[0][0]
    def trafego(self, ciclo):
        self.bd.execute("checkpoint")
        sorteio = np.random.default_rng([self.semente, 2, ciclo]).choice(self.sorteaveis, self.n // 200, replace=False)
        n = self.bd.execute("update doc set texto = reverse(texto) where id = any(%s::uuid[])", ([gerar.ident(self.semente, int(i)) for i in sorteio],)).rowcount
        self.regravar_controles(); return n
    def esquecer_e_limpar(self):
        antes = self.fechar_segmento(); self.bd.execute("checkpoint")
        self.reg["linhas_esquecidas"] = self.bd.execute("update doc set texto = null, v = null where id = any(%s::uuid[])", (self.esquecer_ids,)).rowcount
        self.regravar_controles(); depois = self.fechar_segmento(); self.regravar_controles()
        # o VACUUM FULL não imprime o corte de remoção; por SQL, os dois métodos ficam com o mesmo registro
        corte, proximo, abertas = self.sql("select pg_snapshot_xmin(s)::text::bigint, pg_snapshot_xmax(s)::text::bigint, (select count(*) from pg_stat_activity "
            "where pid <> pg_backend_pid() and (backend_xmin is not null or backend_xid is not null)) from pg_current_snapshot() s")[0]
        self.reg["corte_de_remocao"] = {"corte": corte, "transacoes_atras": proximo - corte, "outras_transacoes_abertas": abertas}
        with open(f"{self.saida}/limpeza.log", "w") as f:
            anotar = lambda d: f.write(f"{d.severity}:  {d.message_primary}\n" + (f"{d.message_detail}\n" if d.message_detail else ""))
            self.bd.add_notice_handler(anotar); t = time.monotonic(); self.bd.execute(METODOS[self.metodo]); self.tempos["limpeza"] = round(time.monotonic() - t, 2)
            self.bd.remove_notice_handler(anotar); f.write("LIMPEZA TERMINOU\n")
        return antes, depois
    def backup(self, ciclo):
        relacoes, pasta = self.partes_do_backup(), f"{NOVO}/{ciclo:02d}"
        self.sh(f"pg_basebackup -h /tmp -U postgres -D {pasta} -X none --checkpoint=fast 2>&1")
        verificado = "successfully verified" in self.sh(f"pg_verifybackup -n {pasta} 2>&1 || true")
        inicio = re.search(r"\(file ([0-9A-F]{24})\)", self.sh(f"cat {pasta}/backup_label"))[1]
        self.feitos[ciclo] = {"inicio": inicio, "relacoes": relacoes}; self.ler_backup(ciclo, "backup", ciclo, pasta)
        return inicio, verificado
    def wal_do_ciclo(self, ciclo, inicio, trechos):
        """Divide o WAL que chegou neste ciclo em partes, lê cada uma e devolve os segmentos de cada parte."""
        segmentos, partes = [a for a in self.sh(f"ls {ARQ}").split() if SEGMENTO.fullmatch(a)], {}
        def nome(s):
            if s >= inicio: return "durante-o-backup"
            if trechos and s > trechos[1]: return "limpeza"
            if trechos and s > trechos[0]: return "esquecimento"
            return "escrita"
        for s in segmentos: partes.setdefault(f"{ciclo:02d}/{nome(s)}", []).append(s)
        for p, ss in partes.items(): self.ler_wal(ciclo, "wal", p, ARQ, ss)
        return partes
    def aplicar_politicas(self, ciclo):
        listas = {}
        for pol in POLITICAS:
            r = f"{REPO}/{pol}"
            if recebe(pol, ciclo): self.sh(f"cp -al {NOVO}/{ciclo:02d} {r}/backup/")        # ligação dura: cada repositório apaga a sua
            self.sh(f"cp -al {ARQ}/* {r}/wal/")
            tem = [int(b) for b in self.sh(f"ls {r}/backup").split()]; ficam = guardar(pol, tem, ciclo)
            vencidos = " ".join(f"{r}/backup/{b:02d}" for b in tem if b not in ficam)
            if vencidos: self.sh(f"rm -r {vencidos}")
            self.sh(f"pg_archivecleanup -b {r}/wal {self.feitos[ficam[0]]['inicio']}")
            listas[pol] = {"backup": self.sh(f"ls {r}/backup").split(), "wal": self.sh(f"ls {r}/wal").split()}
        self.sh(f"rm -r {NOVO}/{ciclo:02d} {ARQ}/*"); return listas
    def reler_repositorio(self, ciclo, pol, lista):
        r = f"{REPO}/{pol}"
        for b in lista["backup"]: self.ler_backup(ciclo, f"repositorio-{pol}", int(b), f"{r}/backup/{b}")
        self.ler_wal(ciclo, f"repositorio-{pol}", "wal", f"{r}/wal", [s for s in lista["wal"] if SEGMENTO.fullmatch(s)])
    def ciclo(self, n):
        reg = {"ciclo": n}; trechos = None
        if n: reg["linhas_trafego"] = self.trafego(n)
        if n == self.pedido: trechos = self.esquecer_e_limpar(); reg["trechos"] = trechos
        self.ler_servidor(n)
        reg["inicio_do_backup"], reg["verificado"] = self.backup(n)
        reg["partes_do_wal"] = self.wal_do_ciclo(n, reg["inicio_do_backup"], trechos)
        reg["repositorios"] = self.aplicar_politicas(n)
        for pol in POLITICAS:
            z = previsto(pol, self.pedido)
            if n in {self.pedido - 1, z - 1, z, ULTIMO}: self.reler_repositorio(n, pol, reg["repositorios"][pol])
        self.reg["ciclos"].append(reg)

    def tudo(self):
        self.registrar_runner(); threading.Thread(target=self.amostrar, daemon=True).start()
        self.passo("dados", self.dados); self.passo("subida", self.subir); self.passo("carga", self.carga); self.passo("indice", self.indice)
        self.passo("analyze", lambda: self.bd.execute("analyze doc")); self.registrar_postgres(); self.passo("assinaturas", self.assinaturas)
        for n in range(ULTIMO + 1): self.passo(f"ciclo_{n:02d}", lambda: self.ciclo(n))
        self.reg["arquivamento"] = dict(zip(("arquivados", "falhas"), self.sql("select archived_count, failed_count from pg_stat_archiver")[0]))
        self.reg["autovacuum_na_tabela"], self.reg["slots_de_replicacao"] = self.sql("select (select autovacuum_count from pg_stat_user_tables where relname = 'doc'), (select count(*) from pg_replication_slots)")[0]
        guardados = self.sql("select histogram_bounds::text::text[] from pg_stats where tablename = 'doc' and attname = 'texto'")[0][0]
        self.reg["histograma"]["de_esquecidos_no_fim"] = len(set(guardados) & set(self.textos_esquecidos))

def principal(metodo, semente, linhas, saida, imagem):
    if metodo not in METODOS: sys.exit(__doc__)
    if int(semente) == f1.SEMENTE_NEGATIVA: sys.exit("a semente 99 é a do controle negativo")
    f1.CONT, f1.PORTA = f"fase2-{metodo}{semente}", 55500 + int(semente) + 100 * (metodo == "F")      # nomes próprios, para testar em paralelo
    if subprocess.run(["docker", "container", "inspect", f1.CONT], capture_output=True).returncode == 0: sys.exit(f"já existe um contêiner {f1.CONT}")
    if os.path.exists(f"{saida}/registro.json"): sys.exit(f"a pasta de saída já foi usada: {saida}")
    os.makedirs(saida, exist_ok=True)
    def parar(*_):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)       # o timeout manda o sinal duas vezes
        raise SystemExit(143)
    signal.signal(signal.SIGTERM, parar)
    e, inicio, codigo = Execucao(metodo, int(semente), int(linhas), os.path.abspath(saida), imagem), time.monotonic(), 1
    try: e.tudo(); codigo = 0
    except SystemExit as s: codigo = s.code; raise
    finally: e.encerrar(codigo, inicio)

if __name__ == "__main__": principal(*sys.argv[1:])
