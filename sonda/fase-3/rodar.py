"""Uma execução da fase 3: um primário e uma réplica física, um pedido de esquecimento e quatro leituras dos dois lados.

  python3 rodar.py CELULA SEMENTE LINHAS SAIDA IMAGEM      # CELULA: S, C ou F, da régua em publico/regua.md

Reaproveita das fases 1 e 2 os dados, a carga, as assinaturas e o registro do ambiente. Não imprime contagem de resto.
Quem confere é o conferir.py. Posições do WAL são números inteiros, em bytes.
"""
import collections, contextlib, importlib.util, json, os, re, signal, subprocess, sys, threading, time
import numpy as np, psycopg

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path += [os.path.join(AQUI, "../fase-2"), os.path.join(AQUI, "../fase-1")]
import gerar, leitor

def _fase2():
    spec = importlib.util.spec_from_file_location("rodar_fase2", os.path.join(AQUI, "../fase-2/rodar.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
f2 = _fase2(); f1 = f2.f1

VACUUM, FULL = f2.METODOS["V"], f2.METODOS["F"]
CELULAS = {"S": VACUUM, "C": VACUUM, "F": FULL}             # C: com um CHECKPOINT enquanto o VACUUM limpa os índices
LADOS, SEGMENTO, ESPERA_S, ETAPA_S = ("primario", "replica"), 16 << 20, 1800, 3600
SQL_POSICAO = "select (pg_current_wal_insert_lsn() - '0/0')::bigint"
SQL_REDO = "select (redo_lsn - '0/0')::bigint from pg_control_checkpoint()"

def lsn(n): return f"{n >> 32:X}/{n & 0xFFFFFFFF:X}"
def segmento(nome): return (int(nome[8:16], 16) << 32) + int(nome[16:], 16) * SEGMENTO        # onde o arquivo do WAL começa
def nome_do_segmento(posicao): return f"00000001{posicao >> 32:08X}{(posicao & 0xFFFFFFFF) // SEGMENTO:08X}"
def waldump(opcoes, inicio, fim):
    """O comando, com o primeiro e o último segmento: sem eles, o pg_waldump mede o segmento pelo primeiro arquivo da pasta, que pode ser um futuro, ainda vazio."""
    return f"pg_waldump {opcoes} -p $PGDATA/pg_wal -s {lsn(inicio)} -e {lsn(fim)} {nome_do_segmento(inicio)} {nome_do_segmento(fim - 1)}"
def valor(bd, q, p=None): return bd.execute(q, p).fetchone()[0]

class Execucao(f2.Execucao):
    def __init__(self, celula, semente, linhas, saida, imagem):
        super(f2.Execucao, self).__init__("A", semente, linhas, saida, imagem); del self.reg["leituras_paginas"]
        self.celula, self.lado, self.bds, self.abertos = celula, "primario", {}, []
        self.conts = {"primario": f1.CONT, "replica": f"{f1.CONT}-replica"}; self.rede = f"{f1.CONT}-rede"
        self.reg |= {"celula": celula, "comando_limpeza": CELULAS[celula], "marcos": {}, "checkpoints": {}, "leituras": []}

    def passo(self, nome, funcao):
        """Um docker exec pode ficar preso, como num teste: a etapa que passa de uma hora para com erro, em vez de gastar o limite da execução."""
        def presa(*_):
            signal.alarm(60); self.soltar(); raise RuntimeError(f"a etapa {nome} passou de {ETAPA_S} s")
        signal.signal(signal.SIGALRM, presa); signal.alarm(ETAPA_S); super().passo(nome, funcao); signal.alarm(0)

    def soltar(self):
        """Um docker exec preso prende também o docker rm do mesmo contêiner: sem os clientes abertos, os dois terminam."""
        for p in self.abertos: p.kill()

    # ---- os dois lados: tudo o que vem das outras fases age no lado atual
    @property
    def bd(self): return self.bds[self.lado]
    @contextlib.contextmanager
    def em(self, lado):
        antes, self.lado = self.lado, lado
        try: yield
        finally: self.lado = antes
    def sh(self, comando, entrada=""):
        r = subprocess.run(["docker", "exec", "-i", self.conts[self.lado], "bash", "-c", "set -eo pipefail; " + comando], input=entrada, capture_output=True, text=True)
        if r.returncode: raise RuntimeError(f"falhou no {self.lado}: {comando[:200]}\n{r.stderr[-500:]}")
        return r.stdout.strip()
    def fluxo(self, comando):
        self.abertos = [p for p in self.abertos if p.poll() is None] + [subprocess.Popen(["docker", "exec", self.conts[self.lado], "bash", "-c", "set -eo pipefail; " + comando], stdout=subprocess.PIPE)]
        return self.abertos[-1]
    def conectar(self, lado): return psycopg.connect(f"host=127.0.0.1 port={f1.PORTA + LADOS.index(lado)} user=postgres dbname=postgres", autocommit=True)

    # ---- preparação
    def subir_lado(self, lado, preparo):
        opcoes = " ".join(f"-c {k}={v}" for k, v in f1.CONFIGURACAO.items())
        f1.saida_de("docker", "run", "-d", "--name", self.conts[lado], "--network", self.rede, "--shm-size=2g", "-e", "PGDATA=/tmp/pgdata", "-p", f"127.0.0.1:{f1.PORTA + LADOS.index(lado)}:5432",
            self.imagem, "bash", "-c", f'{preparo} && exec postgres -c listen_addresses="*" -c unix_socket_directories=/tmp {opcoes}')
        for _ in range(120):
            try: self.bds[lado] = self.conectar(lado); return
            except psycopg.OperationalError: time.sleep(1)
        raise RuntimeError(f"o {lado} não respondeu")
    def subir(self):
        f1.saida_de("docker", "network", "create", self.rede)
        self.subir_lado("primario", 'initdb -U postgres -E UTF8 --locale=C --auth=trust >/dev/null && printf "host all all all trust\\nhost replication all all trust\\n" >> "$PGDATA/pg_hba.conf"')
        for e in ("vector", "pg_repack", "pageinspect"): self.bd.execute(f"create extension {e}")
    def carga(self):
        super().carga()
        self.bd.execute("create table controle (id uuid primary key, texto text, v halfvec(512)) with (autovacuum_enabled = false)")
        self.bd.execute("insert into controle select id, texto, v from doc where id = any(%s::uuid[])", (self.controles,))
    def criar_replica(self): self.subir_lado("replica", f'pg_basebackup -h {self.conts["primario"]} -U postgres -D "$PGDATA" -X stream -R --checkpoint=fast')
    def registrar_lados(self):
        nomes = f1.PARAMETROS + ["hot_standby_feedback", "archive_mode"]; self.reg["postgres"] = {}
        for lado in LADOS:
            with self.em(lado):
                self.reg["postgres"][lado] = dict(self.sql("select name, setting || coalesce(' ' || unit, '') from pg_settings where name = any(%s)", (nomes,)))
                self.reg["postgres"][lado] |= {"slots": valor(self.bd, "select count(*) from pg_replication_slots"), "extensoes": dict(self.sql("select extname, extversion from pg_extension")),
                                               "opcoes_tabela": valor(self.bd, "select reloptions from pg_class where oid = 'doc'::regclass")}
        self.reg["filenode"] = valor(self.bd, "select pg_relation_filenode('doc')")

    # ---- posições do WAL e checkpoints
    def posicao(self): return valor(self.bds["primario"], SQL_POSICAO)
    def esperar(self, funcao, posicao, primario=None, replica=None):
        """Espera a réplica chegar a `posicao`. A de inserção pode cair depois do cabeçalho de uma página ainda vazia: um registro sem dado faz o WAL passar dela."""
        primario, replica, inicio, empurroes = primario or self.bds["primario"], replica or self.bds["replica"], time.monotonic(), 0
        while not valor(replica, f"select {funcao}() >= %s::pg_lsn", (lsn(posicao),)):
            passou = time.monotonic() - inicio
            if passou > ESPERA_S: raise RuntimeError(f"a réplica não chegou a {lsn(posicao)} ({funcao})")
            if passou > empurroes + 1: primario.execute("select pg_logical_emit_message(false, 'fase3', '', true)"); empurroes += 1
            time.sleep(0.02)
    def receber(self, posicao, **k): self.esperar("pg_last_wal_receive_lsn", posicao, **k)
    def aplicar(self, posicao): self.esperar("pg_last_wal_replay_lsn", posicao)
    def checkpoint_do_primario(self): self.receber(self.posicao()); self.bds["primario"].execute("checkpoint")
    def contar_checkpoints(self, quando):
        self.reg["checkpoints"][quando] = dict(zip(("num_timed", "num_requested", "num_done"), self.sql("select num_timed, num_requested, num_done from pg_stat_checkpointer")[0]))

    # ---- leitura
    def ler(self, n, parte, fluxos, onde=None, **extras):
        """Uma linha em leituras.jsonl: quais assinaturas aparecem na união dos `fluxos` [(abrir, transformar)]. `onde` dá o arquivo e a posição de cada cópia.
        Um fluxo só abre quando o anterior acabou: com dois docker exec no mesmo contêiner, o que termina sem ter sido lido prende o outro."""
        achados, lidos = collections.defaultdict(list), 0
        for abrir, transformar in fluxos:
            with abrir() as processo: a, k = leitor.procurar(transformar(processo.stdout), self.padroes)
            if processo.returncode: raise RuntimeError(f"a leitura falhou: leitura {n}, {self.lado}, {parte}")
            lidos += k
            for chave, ps in a.items(): achados[chave] += ps
        linha = {"leitura": n, "lado": self.lado, "parte": parte, "bytes": lidos, **{tipo: {c: sorted(i for t, i, k in achados if (t, k) == (tipo, c)) for c in f2.CLASSES} for tipo in ("sonda", "controle", "negativo")}, **extras}
        if onde: linha["copias"] = [[t, i, c, *onde(p)] for (t, i, c), ps in sorted(achados.items()) if t == "sonda" for p in ps]
        self.anotar("leituras.jsonl", linha)
    def ler_arquivos(self, n, parte, arquivos, relacoes=()):
        """`relacoes`: caminho de cada relação -> nome igual nos dois lados, para comparar posições."""
        limites = np.cumsum([t for _, t in arquivos])
        def onde(p):
            i = int(np.searchsorted(limites, p, "right")); c, t = arquivos[min(i, len(arquivos) - 1)]; base = re.sub(r"(_[a-z]+)?(\.\d+)?$", "", c)
            return (relacoes[base] + c[len(base):] if base in relacoes else c), int(p - limites[min(i, len(arquivos) - 1)] + t)
        self.ler(n, parte, [(lambda: self.cat("$PGDATA", [c for c, _ in arquivos]), lambda f: f)], onde, listados=int(limites[-1]))
    def ler_outros(self, n, relacoes):
        """Um arquivo pode sumir entre a lista e a leitura: o nome vai para o registro, e todos são lidos de novo."""
        sumidos = []
        for _ in range(5):
            arquivos = [(c, t) for c, t in self.separar("$PGDATA", relacoes)["outros"] if not c.startswith("pg_wal/")]
            try: return self.ler_arquivos(n, "outros", arquivos)
            except RuntimeError:
                agora = {c for c, _ in self.listar("$PGDATA")}; faltam = [c for c, _ in arquivos if c not in agora]
                if not faltam: raise
                sumidos += faltam; self.reg.setdefault("arquivos_sumidos", []).append([n, self.lado, faltam])
        raise RuntimeError(f"arquivos sumindo sem parar: {sumidos}")
    def ler_pg_wal(self, n, posicao):
        """Todos os segmentos, sem os cabeçalhos de página, e as imagens de página que o pg_waldump descomprime do WAL escrito até `posicao`."""
        segmentos = [s for s in self.sh("ls $PGDATA/pg_wal").split() if f2.SEGMENTO.fullmatch(s)]
        self.sh(f"rm -rf /tmp/imagens; {waldump('-q --save-fullpage=/tmp/imagens', segmento(segmentos[0]), posicao)}")
        self.ler(n, "pg_wal", [(lambda: self.cat("$PGDATA/pg_wal", segmentos), leitor.SemCabecalhos), (lambda: self.fluxo("find /tmp/imagens -type f -print0 | sort -z | xargs -0 -r cat"), lambda f: f)], segmentos=len(segmentos))
    def ler_lado(self, n, posicao):
        relacoes = self.partes_do_backup(); partes = self.separar("$PGDATA", relacoes)      # os caminhos, perguntados a este lado
        nomes = dict(zip(relacoes["tabela"] + relacoes["indice"], ("doc", "toast", "doc_hnsw")))
        for parte, classes in (("tabela", "heap,texto"), ("indice", "hnsw")):
            self.ler_arquivos(n, parte, partes[parte], nomes)
            with self.cat("$PGDATA", [c for c, _ in partes[parte]]) as c:
                r = subprocess.run([sys.executable, "-I", f1.SONDA, "procurar", self.sondas, classes, f"{n}-{self.lado}-{parte}", "-"], stdin=c.stdout, capture_output=True, text=True, check=True)
            if c.returncode: raise RuntimeError(f"a leitura do sonda2.py falhou: leitura {n}, {self.lado}, {parte}")
            for l in r.stdout.splitlines(): self.anotar("sonda2.jsonl", json.loads(l))
        self.ler_pg_wal(n, posicao); self.ler_outros(n, relacoes)
    def estado(self):
        r = self.bds["replica"]
        return {"streaming": [l[0] for l in self.bds["primario"].execute("select state from pg_stat_replication").fetchall()], "em_recuperacao": valor(r, "select pg_is_in_recovery()"),
                "pausa": valor(r, "select pg_get_wal_replay_pause_state()"), "conflitos": int(valor(r, "select sum(conflicts) from pg_stat_database")),
                "recebida": valor(r, "select (pg_last_wal_receive_lsn() - '0/0')::bigint"), "aplicada": valor(r, "select (pg_last_wal_replay_lsn() - '0/0')::bigint")}
    def leitura(self, n):
        primario, replica = self.bds["primario"], self.bds["replica"]
        self.checkpoint_do_primario(); primario.execute("update controle set texto = texto")
        posicao = self.posicao(); self.receber(posicao)
        if n == 2:                                          # antes do CHECKPOINT da réplica, que pode reciclar o começo do trecho
            try: self.medir_trecho()
            except RuntimeError as e: self.reg["trecho"] = {"erro": str(e)[-500:]}             # reprova pelo critério 6, e as leituras continuam
        else: self.aplicar(posicao)
        reg = {"leitura": n, "primario": posicao, "redo_primario": valor(primario, SQL_REDO), "antes": self.estado(), "redo_replica_antes": valor(replica, SQL_REDO)}
        replica.execute("checkpoint"); reg["redo_replica"] = valor(replica, SQL_REDO)
        for lado in LADOS:
            with self.em(lado): self.ler_lado(n, posicao)
        self.reg["leituras"].append(reg | {"depois": self.estado()})

    # ---- ações
    def esquecer(self):
        marcos = self.reg["marcos"]; self.contar_checkpoints("antes_do_esquecimento"); self.checkpoint_do_primario()
        marcos["redo_do_esquecimento"] = valor(self.bd, SQL_REDO); marcos["antes_do_update"] = self.posicao()
        self.reg["linhas_esquecidas"] = self.bd.execute("update doc set texto = null, v = null where id = any(%s::uuid[])", (self.esquecer_ids,)).rowcount
        marcos["depois_do_update"] = self.posicao(); self.aplicar(marcos["depois_do_update"])
    def pausar(self):
        replica = self.bds["replica"]; replica.execute("select pg_wal_replay_pause()")
        while valor(replica, "select pg_get_wal_replay_pause_state()") != "paused": time.sleep(0.02)
    def checkpoint_no_meio(self, fim):
        """Em outra conexão: espera o VACUUM chegar aos índices e pede o CHECKPOINT. Se o VACUUM acabar antes, não pede, e a conferência reprova."""
        fase = lambda: (primario.execute("select phase from pg_stat_progress_vacuum where relid = 'doc'::regclass").fetchone() or [None])[0]
        with self.conectar("primario") as primario, self.conectar("replica") as replica:
            while fase() != "vacuuming indexes":
                if fim.wait(0.02): return
            self.receber(valor(primario, SQL_POSICAO), primario=primario, replica=replica); primario.execute("checkpoint"); self.reg["fase_na_volta_do_checkpoint"] = fase()
    def limpar(self):
        # o VACUUM FULL não imprime o corte de remoção; por SQL, as três células ficam com o mesmo registro
        corte, proximo, abertas = self.sql("select pg_snapshot_xmin(s)::text::bigint, pg_snapshot_xmax(s)::text::bigint, (select count(*) from pg_stat_activity "
            "where pid <> pg_backend_pid() and (backend_xmin is not null or backend_xid is not null)) from pg_current_snapshot() s")[0]
        self.reg["corte_de_remocao"] = {"corte": corte, "transacoes_atras": proximo - corte, "outras_transacoes_abertas": abertas}
        self.contar_checkpoints("antes_da_limpeza"); fim, ajudante = threading.Event(), None; self.reg["marcos"]["antes_da_limpeza"] = self.posicao()
        if self.celula == "C": ajudante = threading.Thread(target=self.checkpoint_no_meio, args=(fim,), daemon=True); ajudante.start()
        with open(f"{self.saida}/limpeza.log", "w") as f:
            anotar = lambda d: f.write(f"{d.severity}:  {d.message_primary}\n" + (f"{d.message_detail}\n" if d.message_detail else ""))
            self.bd.add_notice_handler(anotar); self.bd.execute(CELULAS[self.celula]); self.bd.remove_notice_handler(anotar); f.write("LIMPEZA TERMINOU\n")
        self.reg["marcos"]["depois_da_limpeza"] = self.posicao(); fim.set()
        if ajudante: ajudante.join()
        self.contar_checkpoints("depois_da_limpeza"); self.receber(self.reg["marcos"]["depois_da_limpeza"])
    def medir_trecho(self):
        """O WAL do esquecimento ao fim da limpeza, lido na réplica: checkpoints, imagens por tipo de registro e, em cada página podada, a ordem das passadas e de todo registro que levou a imagem dela."""
        m, tipos, redos, paginas, passadas = self.reg["marcos"], {}, [], collections.defaultdict(list), {"PRUNE_VACUUM_SCAN": [], "PRUNE_VACUUM_CLEANUP": []}
        alvo, updates = re.compile(rf"rel \d+/\d+/{self.reg['filenode']} (?:fork main )?blk (\d+)( FPW)?"), 0
        with self.em("replica"):
            with self.fluxo(waldump("", m["antes_do_update"], m["depois_da_limpeza"])) as p:
                for l in map(bytes.decode, p.stdout):
                    r = re.match(r"rmgr: (\S+).*? lsn: (\w+)/(\w+),.*? desc: ([\w+]+)", l)
                    if not r: raise RuntimeError(f"linha do pg_waldump fora do formato: {l[:200]}")
                    tipo, onde = r[4], (int(r[2], 16) << 32) + int(r[3], 16); t = tipos.setdefault(f"{r[1]}/{tipo}", {"registros": 0, "imagens": 0, "imagens_da_limpeza": 0})
                    imagens = l.count(" FPW"); t["registros"] += 1; t["imagens"] += imagens; t["imagens_da_limpeza"] += imagens * (onde >= m["antes_da_limpeza"])
                    if tipo == "CHECKPOINT_REDO": redos.append(onde)
                    if not (blocos := alvo.findall(l)): continue
                    updates += r[1] == "Heap" and "UPDATE" in tipo
                    if tipo in passadas: passadas[tipo].append(onde)
                    for bloco, imagem in blocos:
                        if imagem or tipo in passadas: paginas[bloco].append(tipo + ("+imagem" if imagem else ""))
            if p.returncode: raise RuntimeError("o pg_waldump não leu o trecho até o fim")
            for nome, inicio in (("trecho", "antes_do_update"), ("limpeza", "antes_da_limpeza")):
                with open(f"{self.saida}/wal-{nome}.txt", "w") as f: f.write(self.sh(waldump("--stats=record", m[inicio], m["depois_da_limpeza"])) + "\n")
        podadas = collections.Counter(" > ".join(x) for x in paginas.values() if any(t.startswith("PRUNE_VACUUM") for t in x))
        self.reg["trecho"] = {"tipos": tipos, "checkpoint_redo": redos, "updates_na_tabela": updates, "paginas_podadas": dict(podadas),
                              "passadas": {k: {"registros": len(v), "primeiro": min(v, default=None), "ultimo": max(v, default=None)} for k, v in passadas.items()}}
    def retomar(self):
        t = time.monotonic(); self.bds["replica"].execute("select pg_wal_replay_resume()"); self.aplicar(self.reg["marcos"]["depois_da_limpeza"])
        self.reg["segundos_ate_aplicar_a_limpeza"] = round(time.monotonic() - t, 2)
    def trafego(self):
        sorteio = np.random.default_rng([self.semente, 3]).choice(self.sorteaveis, self.n // 10, replace=False)
        self.reg["linhas_trafego"] = self.bd.execute("update doc set texto = reverse(texto) where id = any(%s::uuid[])", ([gerar.ident(self.semente, int(i)) for i in sorteio],)).rowcount

    def tudo(self):
        self.registrar_runner(); threading.Thread(target=self.amostrar, daemon=True).start()
        self.passo("dados", self.dados); self.passo("subida", self.subir); self.passo("carga", self.carga); self.passo("indice", self.indice)
        self.passo("analyze", lambda: self.bd.execute("analyze doc")); self.registrar_postgres(); self.passo("assinaturas", self.assinaturas)
        self.passo("replica", self.criar_replica); self.registrar_lados()
        self.passo("leitura_1", lambda: self.leitura(1)); self.passo("esquecimento", self.esquecer); self.passo("pausa", self.pausar); self.passo("limpeza", self.limpar)
        self.passo("leitura_2", lambda: self.leitura(2)); self.passo("retomada", self.retomar); self.passo("leitura_3", lambda: self.leitura(3))
        self.passo("trafego", self.trafego); self.passo("leitura_4", lambda: self.leitura(4))
        self.reg["autovacuum_na_tabela"] = valor(self.bd, "select autovacuum_count from pg_stat_user_tables where relname = 'doc'")
        self.reg["slots_no_fim"] = {lado: valor(self.bds[lado], "select count(*) from pg_replication_slots") for lado in LADOS}

    def encerrar(self, codigo, inicio):
        signal.alarm(0); self.soltar()
        with open(f"{self.saida}/replica.log", "w") as f: subprocess.run(["docker", "logs", self.conts["replica"]], stdout=f, stderr=subprocess.STDOUT)
        subprocess.run(["docker", "rm", "-fv", self.conts["replica"]], capture_output=True)
        super().encerrar(codigo, inicio); subprocess.run(["docker", "network", "rm", self.rede], capture_output=True)

def principal(celula, semente, linhas, saida, imagem):
    if celula not in CELULAS: sys.exit(__doc__)
    if int(semente) == f1.SEMENTE_NEGATIVA: sys.exit("a semente 99 é a do controle negativo")
    f1.CONT, f1.PORTA = f"fase3-{celula}{semente}", 56000 + 10 * int(semente) + 2 * "SCF".index(celula)      # nomes próprios, para testar em paralelo
    if subprocess.run(["docker", "container", "inspect", f1.CONT], capture_output=True).returncode == 0: sys.exit(f"já existe um contêiner {f1.CONT}")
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
