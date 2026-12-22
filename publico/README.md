# Pacote público de "Esquecer de verdade num sistema com eventos"

Este pacote reúne os dados brutos, os scripts e a régua das medidas do artigo ([`../README.md`](../README.md)). A responsável pelo laboratório aprovou a publicação em 21/12/2026.

**Três registros ainda não estão neste pacote:** `dados/metodos-5m/maquina-1-particionado/vigia.log`, `dados/metodos-5m/maquina-2-celulas-unicas/vigia.log` e `dados/residuo-fisico-5m/ensaio-1m-computador-comum/teste.log`. Eles contêm referências internas do laboratório, e a forma de publicá-los está em decisão. Onde o texto abaixo cita um desses arquivos, a citação vale para o arquivo original.

**Todos os dados são sintéticos**: perfis de candidatos gerados por programa, sem nenhuma pessoa real. Os dados estão **como saíram das máquinas, sem edição**. Os scripts são cópias dos originais com as referências internas retiradas (números de chamado, nomes de equipe, caminhos de pastas internas e nomes de blocos de trabalho); a lógica não mudou. **Nada foi rodado para montar este pacote**: os scripts foram conferidos só quanto à sintaxe.

Os revisores do artigo foram **agentes de IA** (um com papel de administrador de banco de dados e um revisor adversário), e não pessoas. Por isso os dados e os scripts estão abertos: quem quiser contestar um número pode refazer a conta a partir dos arquivos brutos.

## O que tem em cada pasta

| Caminho | Conteúdo |
|---|---|
| `regua.md` | A régua (critério de passar ou não passar) de cada uma das três séries, com a data em que foi congelada. |
| `SHA256SUMS` | Resumo SHA-256 de todos os arquivos do pacote (formato do `shasum -a 256`). |
| `dados/residuo-fisico-5m/execucao-2/` | Série de **resíduo físico em 5 milhões**, a execução que valeu: `sondas.jsonl` (uma linha por sonda e momento), `vacuum.log` e `vacuum-full.log`, `progresso-vacuum.tsv`, `tamanhos.tsv`, `passos.tsv`, `registro.txt` (versões e parâmetros do Postgres), `lapide.log`, e a rodada de recall antes e depois (`e4-antes/`, `e4-depois.*`). |
| `dados/residuo-fisico-5m/execucao-1-interrompida/` | A execução 1 da mesma série, que parou na primeira sonda, antes de qualquer lápide. Fica aqui para não esconder a tentativa. |
| `dados/residuo-fisico-5m/ensaio-1m-computador-comum/` | O ensaio de 1 milhão de linhas, num computador comum (a razão de 3,1 vezes entre o VACUUM e a construção do índice, citada na seção 5.2). O `teste.log` mostra um erro do script na primeira execução, corrigido no script que está em `scripts/`; a execução seguiu a partir da sonda seguinte, com o mesmo estado. |
| `dados/metodos-5m/maquina-1-particionado/` | Série de **métodos de limpeza em 5 milhões**, primeira máquina: as células particionadas (`pg_repack` em 32 partições), a trava de escrita por partição (`sentinela-*.json`) e o resto das sondas. |
| `dados/metodos-5m/maquina-2-celulas-unicas/` | Segunda máquina: as células de tabela única (VACUUM e `pg_repack`, com e sem cifragem), `celulas.jsonl`, `sondas.jsonl`, disco por célula (`disco-*.tsv`), custo de leitura da cifragem (`hidratacao-*.json`) e o `tudo.log` da rodada. |
| `scripts/` | Os dez scripts (abaixo) e a imagem do Postgres com o `pg_repack` (`imagem/Dockerfile`). |

Cada máquina alugada rodou uma série e foi destruída ao fim. Os arquivos `tudo.log`, `vigia.log`, `passos.tsv` e `mem.tsv` são os registros da própria rodada.

### Nomes que aparecem nos dados e nos scripts

Os dados são os originais, e os scripts conservam os identificadores que aparecem neles, para que um confira o outro: o banco e o papel `busca`, a tabela `candidato_doc`, os bancos temporários `a7_cifra` e `a7_part`, a pasta `~/a7-esquecimento` e `~/a7-escala-5m` na máquina alugada, o espaço de nomes `orbit-experimento` do Kubernetes e rótulos como `e4-depois`. São nomes de trabalho do laboratório; não carregam nada além de um nome.

### Os dez scripts

| Script | Para que serve |
|---|---|
| `sonda.py` | Escolhe os perfis esquecidos, as 20 sondas e os 5 controles, e procura a assinatura de 64 bytes do vetor nos arquivos (a sonda da série de resíduo físico). |
| `sonda2.py` | A mesma sonda, com várias assinaturas numa leitura só (vetor, vetor normalizado do índice, texto e chave). |
| `residuo-fisico-5m.sh` | O roteiro da série de resíduo físico: registro da configuração, lápide, sondas, VACUUM, VACUUM FULL. |
| `metodos-5m.sh` | O roteiro da série de métodos: as nove células (VACUUM e `pg_repack`, com e sem cifra, em tabela única e particionada). |
| `biblioteca-metodos.sh` | As funções do roteiro de métodos: clone da base por célula, lápide, ações, bases cifrada e particionada, sondas. |
| `sentinela.py` | A escrita de sentinela a cada 200 ms que mede a trava de escrita durante a limpeza. |
| `hidratacao.py` | O custo de leitura da cifragem (p50 e p95 de chamadas que leem o texto de 200 perfis). |
| `ensaio_carga.py` | Gera as linhas de `candidato_doc` do ensaio num computador comum. |
| `ensaio-1m-vetor.sh` | O ensaio de 1 milhão de linhas com as sondas (a seção abaixo). |
| `ensaio-computador-comum.sh` | O ensaio das células da série de métodos num Postgres descartável, em escala menor. |

## Como rodar o ensaio de 1 milhão de linhas num computador comum

O ensaio mostra, num Postgres descartável, o que as sondas veem depois de anular 1% das linhas, depois do VACUUM e depois do VACUUM FULL, sem custo de nuvem. É o ensaio que gerou os arquivos de `dados/residuo-fisico-5m/ensaio-1m-computador-comum/`. **Não foi executado na montagem do pacote**; foi executado depois, do começo ao fim, só com as instruções abaixo, num Mac com processador ARM, 30 GB de memória para o Docker e contêiner em disco local. Ele precisa de Docker, do cliente `psql`, de Python 3.10 ou mais novo, de uns 15 GB livres em disco (o uso do disco da máquina virtual subiu cerca de 10 GB no pico) e **de umas 2 horas** num computador assim: a carga com o índice levou 22 min, e o passo 4 levou 1 h 22 min (VACUUM 60 min, VACUUM FULL 21 min, o resto são as sondas). Na máquina original (um servidor) o índice levou 213 s, o VACUUM 659 s e o VACUUM FULL 839 s. Rode em segundo plano.

Todos os comandos abaixo rodam numa mesma pasta de trabalho, vazia, que contém uma cópia deste pacote (a pasta `scripts/`). Prepare antes um ambiente Python só para o ensaio (em muitos sistemas o `pip` global é bloqueado):

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install numpy "psycopg[binary]"
```

1. **Suba um Postgres 18 com pgvector** num contêiner, escutando só no próprio computador. A configuração do ensaio original tinha `full_page_writes=off`; com `on` (o padrão), o WAL guarda mais imagens de página, e o resultado do WAL muda. **Use a imagem com a versão fixada**: a etiqueta `pg18` sem versão passou a trazer o pgvector 1.0.0, e o ensaio original rodou com o 0.8.7 (a versão aparece na primeira linha de saída do passo 4). O `maintenance_work_mem=2GB` evita que o VACUUM e a reconstrução do índice no VACUUM FULL usem só os 64 MB padrão; com ele a reconstrução cabe na memória e o VACUUM FULL termina em vez de se arrastar:

   ```sh
   docker run -d --name ensaio-pg --shm-size=2g -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=diag \
     -p 127.0.0.1:55433:5432 pgvector/pgvector:0.8.7-pg18-trixie \
     -c full_page_writes=off -c max_wal_size=4GB -c maintenance_work_mem=2GB
   ```

2. **Gere 1 milhão de vetores sintéticos** de 512 dimensões, em `float16`, no formato que as sondas leem (1.024 bytes por vetor, em ordem little-endian; um arquivo de ids com uma linha por vetor; um manifesto). O original usou vetores de um modelo de embedding, mas a sonda procura bytes, e a assinatura não depende de o vetor ser real:

   ```python
   import json, os, uuid
   import numpy as np
   n, pasta = 1_000_000, "vetores"
   os.makedirs(pasta, exist_ok=True)
   rng = np.random.default_rng(1)
   with open(f"{pasta}/vetores-000.f16", "wb") as f:
       for ini in range(0, n, 50_000):
           x = rng.standard_normal((50_000, 512)).astype("float32")
           x /= np.linalg.norm(x, axis=1, keepdims=True)
           f.write(x.astype("<f2").tobytes())
   open(f"{pasta}/ids-000.txt", "w").write("\n".join(str(uuid.uuid4()) for _ in range(n)) + "\n")
   json.dump({"partes": [{"nome": "000", "linhas": n}], "total": n}, open(f"{pasta}/MANIFESTO.json", "w"))
   ```

3. **Crie e carregue a tabela `doc`**, com os mesmos valores do arquivo, e construa o índice (`m` 24, `ef_construction` 200). Na máquina original a construção levou cerca de 213 s; num Mac com Docker via máquina virtual, cerca de 22 min (grave o script abaixo num arquivo, por exemplo `carga.py`, e rode `python3 carga.py` em segundo plano; o Python carrega o arquivo de vetores inteiro, cerca de 1 GB de memória):

   ```python
   import hashlib, numpy as np, psycopg
   x = np.fromfile("vetores/vetores-000.f16", dtype="<f2").reshape(-1, 512)
   ids = [l.strip() for l in open("vetores/ids-000.txt")]
   with psycopg.connect("host=127.0.0.1 port=55433 user=postgres dbname=diag", autocommit=True) as c:
       c.execute("create extension if not exists vector")
       c.execute("create table doc (id text primary key, f boolean not null, v halfvec(512) not null)")
       with c.cursor().copy("copy doc (id, f, v) from stdin") as cp:
           for u, row in zip(ids, x):
               f = int(hashlib.sha256(u.encode()).hexdigest()[:8], 16) % 25 == 0
               cp.write_row((u, f, "[" + ",".join(f"{v:.6g}" for v in row) + "]"))
       c.execute("set maintenance_work_mem = '2GB'")
       c.execute("create index doc_hnsw on doc using hnsw (v halfvec_cosine_ops) with (m = 24, ef_construction = 200)")
       c.execute("vacuum analyze doc")
   ```

4. **Rode o ensaio**, apontando para a pasta de vetores, na mesma pasta e com o mesmo ambiente Python ativo (o script chama `python3 -I`, que usa o `python3` do ambiente ativo). Ele leva cerca de 1 h 30 min; rode em segundo plano e acompanhe o `ensaio-1m/teste.log`:

   ```sh
   VETORES=$PWD/vetores bash scripts/ensaio-1m-vetor.sh
   ```

   O script escolhe 20 sondas e 5 controles, confere que os controles são achados no arquivo da tabela e no índice (se não forem, ele para), zera o vetor de 10.000 linhas (1%) e procura os bytes antes, depois do `UPDATE`, depois do VACUUM e depois do VACUUM FULL. A saída são linhas JSON, uma por classe e momento, como as de `dados/residuo-fisico-5m/ensaio-1m-computador-comum/teste.log`. Com a imagem fixada e a máquina descrita acima, o resultado foi: depois do VACUUM, 3 das 20 sondas ainda no arquivo da tabela, 0 no índice e 19 no WAL; depois do VACUUM FULL, 0, 0 e 0 (o original deu 2, 0 e 20 depois do VACUUM, e 0, 0 e 4 depois do VACUUM FULL: a contagem no WAL depende de quantos arquivos de WAL antigos ainda estavam lá, e a da tabela varia de uma execução para outra, como o artigo diz). A razão entre o tempo do VACUUM e o da construção do índice ficou entre 2,7 e 3,0 vezes (o original: 3,1). As variáveis `CONT` (nome do contêiner, `ensaio-pg` por padrão), `PORTA` (55433) e `A` (pasta de trabalho) mudam os padrões.

5. **Limpe** quando terminar: `docker rm -fv ensaio-pg`, e `docker rmi pgvector/pgvector:0.8.7-pg18-trixie` se não for usar a imagem de novo. Apague também a pasta `vetores` (cerca de 1 GB).

Os roteiros de 5 milhões (`residuo-fisico-5m.sh`, `metodos-5m.sh`) **não rodam fora do ambiente em que foram escritos**: eles esperam os serviços internos do laboratório (o indexador, o serviço de busca, o gerador da base de 5 milhões) e um cluster Kubernetes com o Postgres. Estão no pacote para que se leia exatamente o que foi feito. O `ensaio-computador-comum.sh` é a versão pequena do roteiro de métodos; ele pede, além dos vetores, as migrações do esquema de `candidato_doc`, que também são internas e não estão no pacote.

## O que ficou fora, e por quê

- **Três scripts de lançamento, vigia e guarda de custo das máquinas alugadas.** Dependem da infraestrutura interna do laboratório (a conta de nuvem, o repositório privado e as pastas do computador de quem os rodou) e não contêm nada da medida.
- **A ferramenta da série de desenvolvimento e o relatório bruto dela.** A ferramenta depende do cluster, dos nomes de serviço e da identidade internos do laboratório. Os números dessa série (8,2 s, 9,2 s, 0 de 40) estão só no texto; o método e as metas, escritos antes, estão em `regua.md`. Isso quer dizer que a série de desenvolvimento **não tem arquivo bruto no pacote**, e a leitura dela depende de confiar no texto.
- **Os arquivos de uma matriz de custo da busca** (consultas, planos de execução e resultados de um outro estudo) que rodou nas mesmas máquinas. Não fazem parte do artigo.
- **Os logs de carga da base de 5 milhões** (cerca de 1,2 MB cada, um por máquina), que registram a carga e não entram em nenhuma conta do texto.
- **Os documentos de resultado internos das séries.** Eles trazem referências internas; o artigo e a `regua.md` os substituem.

## Como conferir

```sh
cd publico && shasum -a 256 -c SHA256SUMS
```
