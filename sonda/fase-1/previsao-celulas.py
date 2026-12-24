"""O que a hipótese da posição (H2) espera em cada célula da fase 1. Conta sem banco, feita antes da rodada.

Modelo da página do Postgres: 8.192 bytes, linhas gravadas do fim para o começo, fillfactor 80. A poda empurra as linhas vivas
para o fim, na ordem dos ponteiros; uma cópia do vetor some quando uma linha viva passa por cima dela.
Simplificação: a versão marcada que não cabe na própria página vai para páginas novas no fim da tabela.

  python3 -I sonda/fase-1/previsao-celulas.py [REPETIÇÕES]     # padrão: 100 tabelas de 60 mil linhas, 1% esquecido
"""
import random, statistics as st, sys

PAGINA, CABECALHO, PONTEIRO, RESERVA, ANULADA = 8192, 24, 4, 1638, 40   # RESERVA: 20% da página (fillfactor 80)

def alinhar(x, a=8): return (x + a - 1) // a * a
def inicio_vetor(texto): return alinhar(24 + 16 + 4 + texto, 4)          # cabeçalho, uuid e texto, antes do halfvec
def tamanho(texto): return alinhar(inicio_vetor(texto) + 8 + 1024)

class Pagina:
    def __init__(self): self.linhas, self.copias = [], set()             # linhas: [dono, início, tamanho, sig, versão, viva]
    def livre(self):
        return min([l[1] for l in self.linhas], default=PAGINA) - CABECALHO - PONTEIRO * len(self.linhas)
    def gravar(self, dono, tam, sig=None, versao=None):
        ini = min([l[1] for l in self.linhas], default=PAGINA) - tam
        self.linhas.append([dono, ini, tam, sig, versao, True])
        if sig is not None: self.copias.add((ini + sig, dono, versao))
    def matar(self, dono):
        for l in self.linhas:
            if l[0] == dono: l[5] = False
    def podar(self):
        if all(l[5] for l in self.linhas): return
        fim, novas = PAGINA, []
        self.linhas = [l for l in self.linhas if l[5]]
        for l in self.linhas:
            fim -= l[2]
            if fim != l[1]: novas.append((fim, l))
            l[1] = fim
        for ini, l in novas:
            self.copias = {c for c in self.copias if c[0] + 64 <= ini or c[0] >= ini + l[2]}
        self.copias |= {(ini + l[3], l[0], l[4]) for ini, l in novas if l[3] is not None}

def execucao(rng, marca, n=60_000):
    textos = [rng.randint(200, 900) for _ in range(n)]
    onde, pag, paginas = [], Pagina(), []
    paginas.append(pag)
    for i, t in enumerate(textos):
        if pag.livre() - tamanho(t) - PONTEIRO < RESERVA:
            pag = Pagina(); paginas.append(pag)
        pag.gravar(i, tamanho(t), inicio_vetor(t) + 408, "anterior"); onde.append(pag)
    por_pagina = n / len(paginas)
    esquecidos = rng.sample(range(n), n // 100); sondas = esquecidos[:20]
    controles = rng.sample(sorted(set(range(n)) - set(esquecidos)), 5)
    if marca:
        cauda = Pagina(); alvos = sorted(sondas + controles)
        for i in alvos:
            t = textos[i] + 33; p = onde[i]
            p.matar(i)
            if p.livre() < tamanho(t) + PONTEIRO:
                if cauda.livre() - tamanho(t) - PONTEIRO < RESERVA: cauda = Pagina()
                p = cauda
            p.gravar(i, tamanho(t), inicio_vetor(t) + 408, "marcada"); onde[i] = p
        for i in alvos:                                                   # a leitura das 25 linhas poda a página cheia
            if onde[i].livre() < RESERVA: onde[i].podar()
    for i in esquecidos:
        onde[i].matar(i)
        if onde[i].livre() < ANULADA + PONTEIRO: onde[i].podar()
        onde[i].gravar(("anulada", i), ANULADA)
    todas = {id(p): p for p in paginas + onde}.values()
    for p in todas: p.podar()                                             # o VACUUM
    s = set(sondas); restos = [c for p in todas for c in p.copias if c[1] in s]
    return len({c[1] for c in restos}), len(restos), sum(c[2] == "anterior" for c in restos), por_pagina

rep = int(sys.argv[1]) if len(sys.argv) > 1 else 100
r = {m: [execucao(random.Random(k), m) for k in range(rep)] for m in (False, True)}
print(f"{rep} tabelas, {r[False][0][3]:.2f} linhas por página")
for m, nome in ((False, "sem marca (A e C)"), (True, "com marca (B e D)")):
    x = [e[0] for e in r[m]]
    print(f"{nome}: sondas com resto, de 20: média {st.mean(x):.1f}, de {min(x)} a {max(x)}; "
          f"com 1 ou menos: {sum(v <= 1 for v in x)}; cópias: média {st.mean(e[1] for e in r[m]):.1f}")
d = [b[0] - a[0] for a, b in zip(r[False], r[True])]
print(f"D (com marca menos sem marca): média {st.mean(d):.1f}, de {min(d)} a {max(d)}")
print(f"com marca, cópias anteriores à marca: {100 * sum(e[2] for e in r[True]) / sum(e[1] for e in r[True]):.1f}%")
