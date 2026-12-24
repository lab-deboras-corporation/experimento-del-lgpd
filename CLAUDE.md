# Regras deste repositório

Este repositório guarda um artigo sobre esquecimento em sistemas com eventos, o pacote público dele e a frente "sonda de esquecimento", que mede o que o artigo declarou não ter medido. O roteiro da frente é a [issue 1](https://github.com/lab-deboras-corporation/experimento-del-lgpd/issues/1). O estado atual está em `sonda/estado.md`: leia antes de começar.

## O que não se toca

- `README.md` é o artigo aprovado pela responsável em 21/12/2026. Não é editado. O PR de uma fase pode **propor** uma linha na seção 8, que só entra com a aprovação dela.
- `publico/README.md` só muda com decisão da responsável.
- `publico/scripts/` e `publico/dados/` são o registro do que rodou. Continuam iguais aos do commit `68d0462`.
- Uma régua mesclada em `publico/regua.md` não muda depois de resultado visto. Se precisar mudar, abra uma issue "Decisão:".

## Método

1. **Régua antes da rodada.** Cada fase abre com um PR que acrescenta a régua em `publico/regua.md`, com a data. A rodada só acontece depois do merge.
2. **Controle positivo obrigatório.** Toda leitura procura também perfis que não foram esquecidos. Leitura que não acha os controles não vale, e a rodada para. Exceção só se a régua da fase a declarar.
3. **Repetição.** No mínimo cinco execuções por célula, com sondas diferentes. O relatório dá a contagem por execução, não só a mediana.
4. **Registro completo.** Versões, parâmetros que mudam o resultado, tamanho do runner e duração. Toda tentativa entra no resultado, inclusive a que falhou.
5. **Só dado sintético**, gerado por programa. Nenhum dado de pessoa real, nem em teste.
6. **Sem custo.** Só o Actions deste repositório público. Nada de máquina alugada, serviço pago ou chave de API.
7. **Limite declarado.** A escala vai até 1 milhão de linhas. Cada relatório diz o que pode não valer em 5 milhões.

Resultado que contradiz o artigo é publicado como saiu. Não se ajusta a rodada até combinar.

## Como o trabalho entra

- Uma fase por vez, e cada uma só começa com a anterior mesclada. Um ramo por PR, com Actions verde.
- A sessão não faz merge sem a responsável pedir naquele PR.
- Resultado em `sonda/fase-N/resultado.md`, com os dados brutos e os resumos SHA-256 ao lado.
- Mudou algo em `publico/`? Atualize o `publico/SHA256SUMS`; `sonda/fase-0/integridade.sh` confere.
- Ao fim, atualize `sonda/estado.md`: o que entrou, a execução do Actions e o que falta.
- Decisão de escopo ou de método vira issue "Decisão: ...", com opções, critério e recomendação.

## Fora de escopo

Opinar sobre a lei; transformar as sondas em ferramenta ou pacote; outros bancos e filas além de Postgres e Kafka; cifragem com a chave fora do banco; logs, métricas, traços e fila de falhas.
