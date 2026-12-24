"""Dados sintéticos da fase 1: id uuid, texto de 200 a 900 letras e vetor de 512. A mesma semente dá sempre os mesmos dados."""
import hashlib, json, os, uuid
import numpy as np

BLOCO = 50_000

def ident(semente, linha):
    return str(uuid.UUID(bytes=hashlib.sha256(f"fase-1:{semente}:{linha}".encode()).digest()[:16], version=4))

def linhas(semente, n):
    """Blocos de (ids, textos, vetores em float16), na ordem da carga."""
    vet, txt = np.random.default_rng([semente, 0]), np.random.default_rng([semente, 1])
    for ini in range(0, n, BLOCO):
        k = min(BLOCO, n - ini)
        x = vet.standard_normal((k, 512)).astype("float32")
        x /= np.linalg.norm(x, axis=1, keepdims=True)
        fim = np.cumsum(txt.integers(200, 901, k))
        letras = txt.integers(97, 123, fim[-1], dtype="uint8").tobytes().decode()
        textos = [letras[a:b] for a, b in zip([0, *fim[:-1].tolist()], fim.tolist())]
        yield [ident(semente, ini + i) for i in range(k)], textos, x.astype("<f2")

def literal(v):
    return "[" + ",".join(f"{c:.6g}" for c in v) + "]"

def gravar(pasta, semente, n):
    """Vetores e ids no formato que o sonda2.py lê. Os textos não vão para o disco: a carga os gera de novo."""
    os.makedirs(pasta)
    with open(f"{pasta}/vetores-000.f16", "wb") as v, open(f"{pasta}/ids-000.txt", "w") as i:
        for ids, _, x in linhas(semente, n):
            v.write(x.tobytes()); i.writelines(u + "\n" for u in ids)
    with open(f"{pasta}/MANIFESTO.json", "w") as f:
        json.dump({"partes": [{"nome": "000", "linhas": n}], "total": n}, f)
