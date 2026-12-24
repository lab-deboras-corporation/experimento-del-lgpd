"""Uma execução da fase 1: Postgres novo, carga, os dois fatores, esquecimento, previsão, VACUUM e leituras. Quem confere é o conferir.py.

  python3 rodar.py CELULA SEMENTE LINHAS SAIDA IMAGEM      # CELULA: A, B, C ou D, da régua em publico/regua.md

Não imprime contagem de resto. Com SIGTERM (o limite de tempo), para, guarda os logs e sai com 143.
"""
import hashlib, json, os, platform, re, shutil, signal, subprocess, sys, tempfile, threading, time
import numpy, psycopg
import gerar, paginas

FATORES = {"A": (False, False), "B": (False, True), "C": (True, False), "D": (True, True)}   # (VACUUM ANALYZE antes, marca)
SEMENTE_NEGATIVA, PORTA, CONT = 99, 55433, "fase1-pg"
AQUI = os.path.dirname(os.path.abspath(__file__))
SONDA = os.path.join(AQUI, "../../publico/scripts/sonda2.py")
VACUUM = "vacuum (verbose, index_cleanup on) doc"
CONFIGURACAO = {"full_page_writes": "on", "wal_compression": "pglz", "wal_level": "logical", "max_wal_size": "4GB", "min_wal_size": "2GB",
                "checkpoint_timeout": "30min", "maintenance_work_mem": "2GB", "log_min_messages": "info"}
PARAMETROS = ["server_version", "autovacuum", "checkpoint_timeout", "data_checksums", "full_page_writes", "maintenance_work_mem", "max_wal_size",
              "max_parallel_maintenance_workers", "min_wal_size", "shared_buffers", "wal_compression", "wal_level", "wal_recycle"]

def saida_de(*cmd): return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()
def meminfo(campo): return int(re.search(rf"^{campo}:\s+(\d+)", open("/proc/meminfo").read(), re.M)[1])
def resumo(caminho):
    with open(caminho, "rb") as f: return hashlib.file_digest(f, "sha256").hexdigest()

class Execucao:
    def __init__(self, celula, semente, linhas, saida, imagem):
        self.celula, self.semente, self.n, self.saida, self.imagem = celula, semente, linhas, saida, imagem
        self.vacuum_antes, self.marca = FATORES[celula]
        self.trab = tempfile.mkdtemp(); self.sondas = f"{self.trab}/sondas.json"; self.negativos = f"{self.trab}/negativos.json"
        self.tempos, self.fim_amostra = {}, threading.Event()
        self.reg = {"celula": celula, "semente": semente, "linhas": linhas, "esquecidos": linhas // 100, "tempos": self.tempos, "leituras_paginas": {}}

    # ---- apoio
    def gravar(self, nome, dado):
        with open(f"{self.saida}/{nome}", "w") as f: json.dump(dado, f, ensure_ascii=False, indent=1); f.write("\n")
    def passo(self, nome, funcao):
        print(f"== {nome} {time.strftime('%H:%M:%S', time.gmtime())}", flush=True); t = time.monotonic(); funcao()
        self.tempos[nome] = round(time.monotonic() - t, 2)
    def sql(self, q, p=None): return self.bd.execute(q, p).fetchall()
    def amostrar(self):
        with open(f"{self.saida}/recursos.tsv", "w") as f:
            while not self.fim_amostra.wait(5):
                f.write(f"{int(time.time())}\t{shutil.disk_usage(self.trab).free // 1024}\t{meminfo('MemAvailable')}\n"); f.flush()
    def sonda2(self, *args, entrada=None): return subprocess.run([sys.executable, "-I", SONDA, *args], input=entrada, text=True, check=True, capture_output=True).stdout
    def alvos(self): return open(self.sondas + ".alvos").read().split()

    # ---- preparação
    def registrar_runner(self):
        self.reg["runner"] = {"imagem": f"{os.environ.get('ImageOS', 'local')} {os.environ.get('ImageVersion', '')}".strip(), "cpus": os.cpu_count(),
            "cpu": re.search(r"model name\s*: (.*)", open("/proc/cpuinfo").read())[1], "memoria_kb": meminfo("MemTotal"), "kernel": platform.release(),
            "docker": saida_de("docker", "version", "--format", "{{.Server.Version}}"), "python": platform.python_version(), "numpy": numpy.__version__,
            "imagem_postgres": saida_de("docker", "image", "inspect", self.imagem, "--format", "{{.Id}}")}
        self.reg["disco_livre_antes_kb"] = shutil.disk_usage(self.trab).free // 1024
    def dados(self):
        v = f"{self.trab}/vetores"; gerar.gravar(v, self.semente, self.n)
        self.reg["entrada_sha256"] = {a: resumo(f"{v}/{a}") for a in ("vetores-000.f16", "ids-000.txt")}
        self.sonda2("escolher", v, str(self.reg["esquecidos"]), self.sondas)
    def subir(self):
        opcoes = " ".join(f"-c {k}={v}" for k, v in CONFIGURACAO.items())
        saida_de("docker", "run", "-d", "--name", CONT, "--shm-size=2g", "-e", "PGDATA=/tmp/pgdata", "-p", f"127.0.0.1:{PORTA}:5432", self.imagem, "bash", "-c",
            'initdb -U postgres -E UTF8 --locale=C --auth=trust >/dev/null && echo "host all all all trust" >> "$PGDATA/pg_hba.conf" && '
            f'exec postgres -c listen_addresses="*" -c unix_socket_directories=/tmp {opcoes}')
        for _ in range(60):
            try: self.bd = psycopg.connect(f"host=127.0.0.1 port={PORTA} user=postgres dbname=postgres", autocommit=True); break
            except psycopg.OperationalError: time.sleep(1)
        for e in ("vector", "pg_repack", "pageinspect"): self.bd.execute(f"create extension {e}")
    def carga(self):
        alvos, textos_alvos, letras = set(self.alvos()), {}, hashlib.sha256()
        self.bd.execute("create table doc (id uuid primary key, texto text, v halfvec(512)) with (fillfactor = 80, autovacuum_enabled = false)")
        with self.bd.cursor().copy("copy doc (id, texto, v) from stdin") as cp:
            for ids, textos, x in gerar.linhas(self.semente, self.n):
                for u, t, v in zip(ids, textos, x):
                    cp.write_row((u, t, gerar.literal(v))); letras.update(t.encode())
                    if u in alvos: textos_alvos[u] = t
        self.textos = textos_alvos; self.reg["entrada_sha256"]["textos"] = letras.hexdigest()
    def indice(self):
        self.bd.execute("create index doc_hnsw on doc using hnsw (v halfvec_cosine_ops) with (m = 24, ef_construction = 200)")
    def registrar_postgres(self):
        self.reg["postgres"] = dict(self.sql("select name, setting || coalesce(' ' || unit, '') from pg_settings where name = any(%s)", (PARAMETROS,)))
        self.reg["extensoes"] = dict(self.sql("select extname, extversion from pg_extension"))
        self.reg["opcoes_tabela"] = self.sql("select reloptions from pg_class where oid = 'doc'::regclass")[0][0]
        self.reg["opcoes_vacuum"] = VACUUM
    def marcar(self):
        self.bd.execute("alter table doc alter column texto set storage external")
        self.reg["linhas_marcadas"] = self.bd.execute(
            "update doc set texto = texto || ' ' || md5(id::text || random()::text) where id = any(%s::uuid[]) and texto is not null", (self.alvos(),)).rowcount
    def ler_alvos(self):
        a = (self.alvos(),)
        self.sonda2("normalizadas", self.sondas, entrada="\n".join(l[0] for l in self.sql("select id::text || '|' || l2_normalize(v)::text from doc where id = any(%s::uuid[])", a)))
        marcas = self.sql("select id::text || '|' || encode(convert_to(right(texto, 32), 'UTF8'), 'hex') || '|' from doc where id = any(%s::uuid[])", a)
        if self.marca: self.sonda2("extras", self.sondas, entrada="\n".join(l[0] for l in marcas))
    def preparar_negativos(self):
        ids, _, x = next(gerar.linhas(SEMENTE_NEGATIVA, 20))
        sondas = [{"id": u, "heap": v.tobytes()[400:464].hex()} for u, v in zip(ids, x)]
        controles = json.load(open(self.sondas))["controles"]
        with open(self.negativos, "w") as f: json.dump({"sondas": sondas, "controles": [{"id": c["id"], "heap": c["heap"]} for c in controles]}, f)
        normais = self.sql("select id || '|' || l2_normalize(v::halfvec(512))::text from unnest(%s::text[], %s::text[]) as t(id, v)", (ids, [gerar.literal(v) for v in x]))
        self.sonda2("normalizadas", self.negativos, entrada="\n".join(l[0] for l in normais))
        s = json.load(open(self.negativos))                                 # os controles já têm a assinatura do índice, lida do banco
        for c, orig in zip(s["controles"], controles): c["hnsw"] = orig["hnsw"]
        with open(self.negativos, "w") as f: json.dump(s, f)

    # ---- leituras
    def arquivos(self, relacao):
        rel = self.sql("select pg_relation_filepath(%s::regclass)", (relacao,))[0][0]
        return saida_de("docker", "exec", CONT, "sh", "-c", f"cd $PGDATA && ls {rel} {rel}.[0-9]* 2>/dev/null | sort -V").split()
    def cat(self, arquivos): return subprocess.Popen(["docker", "exec", CONT, "sh", "-c", f"cd $PGDATA && cat {' '.join(arquivos)}"], stdout=subprocess.PIPE)
    def procurar(self, arquivos, sondas, classes, rotulo, destino):
        with self.cat(arquivos) as c:
            r = subprocess.run([sys.executable, "-I", SONDA, "procurar", sondas, classes, rotulo, "-"], stdin=c.stdout, stdout=subprocess.PIPE, text=True, check=True)
        if c.returncode: raise RuntimeError(f"a leitura dos arquivos falhou em {rotulo}")     # leitura cortada não vira contagem
        with open(f"{self.saida}/{destino}", "a") as f: f.write(r.stdout)
    def ler(self, momento):
        self.bd.execute("checkpoint")
        toast = self.sql("select reltoastrelid::regclass::text from pg_class where oid = 'doc'::regclass")[0][0]
        tabela, indice = self.arquivos("doc") + self.arquivos(toast), self.arquivos("doc_hnsw")
        for sondas, destino, heap in ((self.sondas, "sondas.jsonl", "heap,texto" if self.marca else "heap"), (self.negativos, "negativos.jsonl", "heap")):
            self.procurar(tabela, sondas, heap, f"{momento}-tabela", destino)
            self.procurar(indice, sondas, "hnsw", f"{momento}-indice", destino)
        tam = self.sql("select pg_relation_size('doc'), pg_relation_size(%s::regclass), pg_relation_size('doc_hnsw')", (toast,))[0]
        self.reg.setdefault("tamanhos_bytes", {})[momento] = dict(zip(("tabela", "toast", "indice"), tam))
    def pagina(self, numero):
        linhas = self.sql("select lp, lp_off, lp_len, lp_flags, coalesce(t_xmin::text::bigint, 0), coalesce(t_xmax::text::bigint, 0) "
                          "from heap_page_items(get_raw_page('doc', %s)) order by lp", (numero,))
        return {"linhas": [dict(zip(("lp", "inicio", "tamanho", "tipo", "xmin", "xmax"), l)) for l in linhas],
                "bytes": self.sql("select get_raw_page('doc', %s)", (numero,))[0][0]}
    def copias(self):
        s = json.load(open(self.sondas))
        nomes = {**{f"sonda-{i + 1}": x for i, x in enumerate(s["sondas"])}, **{f"controle-{i + 1}": x for i, x in enumerate(s["controles"])}}
        self.assinaturas = {k: bytes.fromhex(x["heap"]) for k, x in nomes.items()}; self.ids = {k: x["id"] for k, x in nomes.items()}
        with self.cat(self.arquivos("doc")) as c: achadas = paginas.localizar(c.stdout, self.assinaturas)
        return achadas, {b: self.pagina(b) for b in sorted({b for _, b, _ in achadas})}
    def retrato(self, nome, achadas, pags):
        self.reg["leituras_paginas"][nome] = len(achadas)
        return {"copias": achadas, "paginas": {b: p["linhas"] for b, p in pags.items()}}
    def prever(self):
        achadas, self.pags = self.copias(); dado = self.retrato("depois-update", achadas, self.pags); self.previstas = []
        for nome, b, pos in achadas:
            if not nome.startswith("sonda"): continue
            p = self.pags[b]; c = {"sonda": nome, "pagina": b, "posicao": pos, "previsao": paginas.previsao(p, pos)}
            if self.marca: c["origem"] = paginas.origem(p, pos, self.textos[self.ids[nome]].encode())
            self.previstas.append(c)
        for c in self.previstas if self.marca else []:
            irmas = [x["posicao"] for x in self.previstas if (x["sonda"], x["pagina"], x["origem"]) == (c["sonda"], c["pagina"], "marcada")]
            c["vizinha_viva"] = paginas.vizinha(self.pags[c["pagina"]], irmas) if irmas else None
        self.gravar("previsao.json", {**dado, "previstas": self.previstas})
        self.reg["previsao_sha256"] = resumo(f"{self.saida}/previsao.json"); print("sha256 da previsão, antes do VACUUM:", self.reg["previsao_sha256"], flush=True)
    def conferir_paginas(self):
        achadas, pags = self.copias(); dado = self.retrato("depois-vacuum", achadas, pags); vistas = []
        for c in self.previstas:
            p = self.pagina(c["pagina"])["bytes"][c["posicao"]:c["posicao"] + paginas.ASSINATURA]
            vistas.append({**c, "observada": "sobra" if p == self.assinaturas[c["sonda"]] else "apagada"})
        self.gravar("paginas-depois.json", {**dado, "conferidas": vistas})

    # ---- ações
    def esquecer(self):
        ids = open(self.sondas + ".ids").read().split()
        self.reg["linhas_esquecidas"] = sum(self.bd.execute("update doc set texto = null, v = null where id = any(%s::uuid[])", (ids[k:k + 1000],)).rowcount
                                            for k in range(0, len(ids), 1000))
    def contadores(self): return dict(zip(("vacuum", "autovacuum"), self.sql("select vacuum_count, autovacuum_count from pg_stat_user_tables where relname = 'doc'")[0]))
    def vacuum(self):
        self.reg["slots_de_replicacao"] = self.sql("select count(*) from pg_replication_slots")[0][0]
        self.reg["outras_transacoes_abertas"] = self.sql("select count(*) from pg_stat_activity where pid <> pg_backend_pid() and (backend_xmin is not null or backend_xid is not null)")[0][0]
        with open(f"{self.saida}/vacuum.log", "w") as f:
            anotar = lambda d: f.write(f"{d.severity}:  {d.message_primary}\n" + (f"{d.message_detail}\n" if d.message_detail else ""))
            self.bd.add_notice_handler(anotar); self.bd.execute(VACUUM); self.bd.remove_notice_handler(anotar); f.write("VACUUM\n")

    def tudo(self):
        self.registrar_runner(); threading.Thread(target=self.amostrar, daemon=True).start()
        self.passo("dados", self.dados); self.passo("subida", self.subir); self.passo("carga", self.carga); self.passo("indice", self.indice)
        self.passo("analyze", lambda: self.bd.execute("analyze doc")); self.registrar_postgres()
        if self.vacuum_antes: self.passo("vacuum_analyze", lambda: self.bd.execute("vacuum analyze doc"))
        if self.marca: self.passo("marca", self.marcar)
        self.passo("assinaturas", self.ler_alvos); self.preparar_negativos()
        self.passo("leitura_antes", lambda: self.ler("antes")); self.reg["contadores_antes_do_esquecimento"] = self.contadores()
        self.passo("esquecimento", self.esquecer); self.passo("leitura_depois_update", lambda: self.ler("depois-update")); self.passo("previsao", self.prever)
        self.passo("vacuum", self.vacuum); self.passo("leitura_depois_vacuum", lambda: self.ler("depois-vacuum")); self.passo("conferencia_paginas", self.conferir_paginas)
        self.reg["contadores_no_fim"] = self.contadores()

    def encerrar(self, codigo, inicio):
        self.fim_amostra.set(); self.reg["codigo"] = codigo; self.tempos["total"] = round(time.monotonic() - inicio, 1)
        self.reg["disco_livre_depois_kb"] = shutil.disk_usage(self.trab).free // 1024
        shutil.rmtree(self.trab, ignore_errors=True)                         # com o disco cheio, abre espaço para as provas
        with open(f"{self.saida}/servidor.log", "w") as f: subprocess.run(["docker", "logs", CONT], stdout=f, stderr=subprocess.STDOUT)
        subprocess.run(["docker", "rm", "-fv", CONT], capture_output=True); self.gravar("registro.json", self.reg)

def principal(celula, semente, linhas, saida, imagem):
    if int(semente) == SEMENTE_NEGATIVA: sys.exit(f"a semente {SEMENTE_NEGATIVA} é a do controle negativo")
    if subprocess.run(["docker", "container", "inspect", CONT], capture_output=True).returncode == 0: sys.exit(f"já existe um contêiner {CONT}")
    if os.path.exists(f"{saida}/registro.json"): sys.exit(f"a pasta de saída já foi usada: {saida}")
    os.makedirs(saida, exist_ok=True)
    def parar(*_):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)       # o timeout manda o sinal duas vezes
        raise SystemExit(143)
    signal.signal(signal.SIGTERM, parar)
    e, inicio, codigo = Execucao(celula, int(semente), int(linhas), os.path.abspath(saida), imagem), time.monotonic(), 1
    try: e.tudo(); codigo = 0
    except SystemExit as s: codigo = s.code; raise
    finally: e.encerrar(codigo, inicio)

if __name__ == "__main__": principal(*sys.argv[1:])
