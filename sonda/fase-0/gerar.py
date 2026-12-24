"""Gera os vetores e ids de uma execução (passo 2 do publico/README.md, com linhas e semente como parâmetros).

  python3 gerar.py carga PASTA LINHAS SEMENTE       # vetores-000.f16, ids-000.txt e MANIFESTO.json
  python3 gerar.py negativos SAIDA SEMENTE          # as 20 primeiras linhas de uma semente que nunca é carregada

Os ids têm 10 caracteres (a semente seguida do número da linha): com UUID, o UPDATE do ensaio passa do limite de 128 KiB
por argumento do Linux. Ver a régua da fase 0 em publico/regua.md.
"""
import json, os, sys
import numpy as np

BLOCO = 50_000

def ident(semente, linha):
    assert 1 <= semente <= 9 and linha < 10**9
    return f"{semente}{linha:09d}"

def blocos(semente, n):
    rng = np.random.default_rng(semente)
    for ini in range(0, n, BLOCO):
        x = rng.standard_normal((BLOCO, 512)).astype("float32")
        x /= np.linalg.norm(x, axis=1, keepdims=True)
        yield x[: n - ini].astype("<f2")

def carga(pasta, n, semente):
    os.makedirs(pasta, exist_ok=True)
    with open(f"{pasta}/vetores-000.f16", "wb") as f:
        for x in blocos(semente, n):
            f.write(x.tobytes())
    with open(f"{pasta}/ids-000.txt", "w") as f:
        f.writelines(ident(semente, k) + "\n" for k in range(1, n + 1))
    with open(f"{pasta}/MANIFESTO.json", "w") as f:
        json.dump({"partes": [{"nome": "000", "linhas": n}], "total": n}, f)

def negativos(saida, semente):
    """No formato do sonda.py; a assinatura do índice entra depois, por `sonda.py normalizadas`."""
    x = next(blocos(semente, 20))
    sondas = [{"id": ident(semente, k + 1), "heap": v.tobytes()[400:464].hex()} for k, v in enumerate(x)]
    with open(saida, "w") as f:
        json.dump({"sondas": sondas, "controles": []}, f)
    for s, v in zip(sondas, x):  # "id|vetor", com a mesma precisão da carga
        print(s["id"] + "|[" + ",".join(f"{c:.6g}" for c in v) + "]")

if __name__ == "__main__":
    if sys.argv[1] == "carga":
        carga(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
    else:
        negativos(sys.argv[2], int(sys.argv[3]))
