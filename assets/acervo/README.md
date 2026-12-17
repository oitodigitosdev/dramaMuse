# Acervo de imagens (xilogravura sombria)

`indice.json` é a fonte da verdade; cada versão é `imagens/<id>/v00N.jpg`.

## Regras

- `proposta` não é reaproveitada; `aprovada` é (maior versão); `rejeitada` some.
- Imutável: versão nova é arquivo novo (`O_EXCL` + `sha256`), nunca editada.
- Aprovação é sempre humana.
- Sem referência, sem geração: nenhum rosto é inventado.

As imagens ficam guardadas como referência (por exemplo, `assets/acervo/imagens/dalva/v002.jpg` é usada por `tests/test_avulso_pipeline.py`); a CLI de acervo foi removida.
