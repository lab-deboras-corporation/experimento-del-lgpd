"""O leitor da fase 2: diz QUAIS assinaturas aparecem num fluxo de bytes, e onde. Sem banco."""
import io

BLOCO, PAGINA, SEGMENTO = 64 << 20, 8192, 16 << 20

def procurar(fluxo, padroes):
    """({chave: [posições]}, bytes lidos). `padroes` é {chave: bytes}; chaves com os mesmos bytes são lidas uma vez só."""
    unicos = {}
    for chave, p in padroes.items(): unicos.setdefault(p, []).append(chave)
    achados, cauda, lidos, sobra = {}, b"", 0, max(map(len, unicos)) - 1
    while bloco := fluxo.read(BLOCO):
        buf, base = cauda + bloco, lidos - len(cauda); lidos += len(bloco)
        for p, chaves in unicos.items():
            i = buf.find(p)
            while i >= 0:
                if i + len(p) > len(cauda):          # inteira na cauda: já contada no bloco anterior
                    for c in chaves: achados.setdefault(c, []).append(base + i)
                i = buf.find(p, i + 1)
        cauda = buf[-sobra:]
    return achados, lidos

class SemCabecalhos(io.RawIOBase):
    """Segmentos do WAL em sequência, sem os cabeçalhos de página, que podem cortar uma assinatura ao meio."""
    def __init__(self, fluxo): self.fluxo, self.posicao = fluxo, 0
    def read(self, n=BLOCO):
        b = self.fluxo.read(n - n % PAGINA)
        if len(b) % PAGINA: raise ValueError("segmento do WAL incompleto")
        inicio, self.posicao = self.posicao, self.posicao + len(b)
        return b"".join(b[i + (40 if (inicio + i) % SEGMENTO == 0 else 24):i + PAGINA] for i in range(0, len(b), PAGINA))
