#!/bin/bash
# Critério 1 da régua: o pacote confere com o SHA256SUMS, nada sobra fora da lista, e scripts e dados são os da publicação.
set -euo pipefail
cd "$(dirname "$0")/../.."
( cd publico && sha256sum -c --quiet SHA256SUMS
  diff <(awk '{print $2}' SHA256SUMS | sort) <(find . -type f ! -path ./SHA256SUMS | sort) )
git diff --exit-code --stat 68d0462 -- publico/scripts publico/dados
echo "integridade: ok"
