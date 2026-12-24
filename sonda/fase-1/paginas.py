"""Onde está cada cópia do vetor na tabela, e o que a hipótese da posição (H2) prevê para ela. Sem banco: recebe bytes e ponteiros.

A regra está na régua da fase 1, em "Leitura das páginas". Uma página aqui é um dicionário:
  {"linhas": [{"lp", "inicio", "tamanho", "tipo", "xmin", "xmax"}, ...], "bytes": bytes da página}
`tipo` é o lp_flags do Postgres: 0 sem uso, 1 normal, 2 redirecionado, 3 morto.
"""
PAGINA, ASSINATURA, ANTES = 8192, 64, 400 + 8   # a assinatura começa 400 bytes depois do cabeçalho de 8 bytes do halfvec
MARCA = 33                                      # um espaço e 32 letras do md5

def localizar(fluxo, padroes):
    """[(padrão, página, posição na página)] de cada cópia de cada padrão, lendo o arquivo em sequência."""
    achados, cauda, base = [], b"", 0
    while bloco := fluxo.read(64 << 20):
        buf = cauda + bloco
        for nome, p in padroes.items():
            i = buf.find(p)
            while i >= 0:
                achados.append((nome, *divmod(base + i, PAGINA))); i = buf.find(p, i + 1)
        cauda = buf[-(ASSINATURA - 1):]; base += len(buf) - len(cauda)
    return sorted(achados, key=lambda a: a[1:])

def vivas(pagina):
    return [l for l in pagina["linhas"] if l["tipo"] == 1 and l["xmax"] == 0]

def alinhar(x):
    return (x + 7) // 8 * 8

def depois_da_poda(pagina):
    """Intervalos ocupados pelas linhas vivas depois do VACUUM."""
    if not any(l["tipo"] == 1 and l["xmax"] != 0 for l in pagina["linhas"]):
        return [(l["inicio"], l["inicio"] + alinhar(l["tamanho"])) for l in vivas(pagina)]
    fim, ocupados = PAGINA, []
    for l in sorted(vivas(pagina), key=lambda l: l["lp"]):
        ocupados.append((fim - alinhar(l["tamanho"]), fim)); fim -= alinhar(l["tamanho"])
    return ocupados

def previsao(pagina, posicao):
    return "apagada" if any(a < posicao + ASSINATURA and posicao < b for a, b in depois_da_poda(pagina)) else "sobra"

def origem(pagina, posicao, texto):
    """marcada | anterior | indeterminada, pelo que está gravado logo antes do vetor. O alinhamento deixa até 3 zeros no meio."""
    antes = pagina["bytes"][:posicao - ANTES]
    for zeros in range(4):
        trecho = antes[:len(antes) - zeros]
        if antes[len(trecho):] != b"\0" * zeros: break
        if trecho.endswith(texto): return "anterior"
        if trecho[:-MARCA].endswith(texto) and trecho[-MARCA:-MARCA + 1] == b" ": return "marcada"
    return "indeterminada"

def vizinha(pagina, posicoes):
    """Há linha viva com vetor gravada depois da versão marcada? `posicoes`: as cópias marcadas da sonda nesta página."""
    ponteiros = [l["inicio"] for l in pagina["linhas"] if l["tipo"] == 1 and any(l["inicio"] <= p < l["inicio"] + l["tamanho"] for p in posicoes)]
    limite = min(ponteiros or posicoes)
    return any(l["inicio"] < limite and l["tamanho"] > 1024 for l in vivas(pagina))
