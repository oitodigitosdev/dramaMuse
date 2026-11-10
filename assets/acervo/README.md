# Acervo de imagens (xilogravura sombria)

`indice.json` é a fonte da verdade; cada versão é `imagens/<id>/v00N.jpg`. Raiz:
`--acervo DIR` ou `DRAMAMUSE_ACERVO` (padrão `assets/acervo/`).

## Regras

- `proposta` não é reaproveitada; `aprovada` é (maior versão); `rejeitada` some.
- Imutável: versão nova é arquivo novo (`O_EXCL` + `sha256`), nunca editada.
- Aprovação é sempre humana: só `aprovar <id> <versao>` (ou `rejeitar`).
- Sem referência, sem geração: só o slot `None` da `dalva` sai em
  `aguarda_referencia` — nenhum rosto é inventado.
- `--gerar --gerador runware` exige `--confirmo-custo` e não chama se o custo
  estimado passar do `--teto-usd`; `mock` é placeholder local, sem rede.
