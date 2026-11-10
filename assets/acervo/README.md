# Acervo de imagens (xilogravura sombria)

Layout: `indice.json` (fonte da verdade) + `imagens/<id>/v001.jpg` (uma versão
por arquivo). Raiz: `--acervo DIR` ou `DRAMAMUSE_ACERVO` (padrão `assets/acervo/`).

## Estados

- `proposta`: gerada, aguardando revisão humana. Não é reaproveitada.
- `aprovada`: liberada para reuso; `buscar` devolve a maior versão aprovada.
- `rejeitada`: descartada; nunca é selecionada nem sobrescrita.

## Regras

- **Imutabilidade**: cada versão é um arquivo novo (`O_EXCL`, `sha256`). Nada
  é editado no lugar.
- **Aprovação é sempre humana**: só `aprovar <id> <versao>` (ou `rejeitar`)
  muda o estado, chamado por uma pessoa; o planejamento nunca aprova.
- **Sem referência, sem geração**: o slot da `dalva` é `None` em
  `REFERENCIAS`; qualquer pedido dela sai em `aguarda_referencia` e não é
  gerado — nenhum rosto é inventado.
- **Custo**: `--gerar --gerador runware` exige `--confirmo-custo` e para antes
  de passar de `--teto-usd`; `--gerador mock` é placeholder local, sem rede.
