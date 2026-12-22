"""Ensaio num computador comum: gera, em CSV para o COPY, N linhas de candidato_doc com os vetores reais de 512
dimensões de um arquivo de vetores (só vetor e id; o texto é sintético). Uso: python3 -I ensaio_carga.py VETORES_DIR N > linhas.csv"""
import csv, struct, sys
pasta, n = sys.argv[1], int(sys.argv[2])
ids = open(f"{pasta}/ids-000.txt").read().split("\n")[:n]
w = csv.writer(sys.stdout, lineterminator="\n")
with open(f"{pasta}/vetores-000.f16", "rb") as f:
    for i, cid in enumerate(ids):
        v = struct.unpack("<512e", f.read(1024))
        texto = f"Perfil sintético de ensaio {cid}. " + ("Experiência em sistemas, dados e produto. " * 24)
        w.writerow([cid, 1, texto, "[" + ",".join(repr(x) for x in v) + "]", "false", "{}", "qwen3-embedding:0.6b", "2026-12-18T00:00:00Z", "false", "{}"])
