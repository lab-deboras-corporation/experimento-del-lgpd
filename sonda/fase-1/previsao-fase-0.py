"""Conta feita depois da fase 0, sem banco e sem rodada: a posição da linha na página prevê o resto na tabela?

Na tabela `doc` da fase 0 cabem 7 linhas por página, na ordem da carga, gravadas do fim da página para o começo. Ao
compactar a página, o VACUUM empurra as linhas vivas para o fim. A cópia de uma linha esquecida sobra quando a posição dela
(1 = a primeira gravada) é maior que o número de linhas vivas da página: aí nenhuma viva passa a ocupar aqueles bytes.

  python3 -I sonda/fase-1/previsao-fase-0.py      # compara com as contagens publicadas em sonda/fase-0/resultado.md
"""
import hashlib

POR_PAGINA, ESQUECIDOS, SONDAS = 7, 10_000, 20
OBSERVADO = {1: 2, 2: 6, 3: 4, 4: 6, 5: 4, 6: 7}  # tabela, depois do VACUUM, nas duas rodadas da fase 0

def previsto(semente, n):
    # os ids do gerar.py e a escolha do sonda.py: os primeiros pelo sha256 do id
    ordem = sorted(range(n), key=lambda k: hashlib.sha256(f"{semente}{k + 1:09d}".encode()).digest())
    esquecidos = set(ordem[:ESQUECIDOS])
    def sobra(k):
        ini = k - k % POR_PAGINA
        vivas = sum(j not in esquecidos for j in range(ini, min(ini + POR_PAGINA, n)))
        return k % POR_PAGINA + 1 > vivas
    return sum(map(sobra, ordem[:SONDAS]))

for semente, observado in OBSERVADO.items():
    print(f"semente {semente}: previsto {previsto(semente, 1_000_000 if semente == 6 else 100_000)}, observado {observado}")
