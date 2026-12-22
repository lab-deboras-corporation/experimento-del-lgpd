# A imagem do Postgres da máquina de teste: a mesma do operador CloudNativePG (PG 18.7) com o pg_repack 1.5.3 do
# repositório PGDG. O pgcrypto e o pgvector já vêm na imagem (contrib e extensão do pgvector). Montada na máquina de teste e
# importada no k3s; testada antes num computador comum (ensaio-computador-comum.sh). O nome do pacote vem do índice do PGDG (trixie, amd64):
# postgresql-18-repack 1.5.3-3.pgdg13+1.
ARG BASE=ghcr.io/cloudnative-pg/postgresql:18.7-202611160820-standard-trixie
FROM ${BASE}
USER root
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-18-repack && rm -rf /var/lib/apt/lists/*
USER 26
