# dramaMuse

O dramaMuse transforma uma premissa de terror folclórico em um **vídeo vertical 9:16 em inglês** para o canal *Legends in Ink*. Cada história é independente. A ferramenta de linha de comando reúne roteiro, narração, ilustrações, trilha e legendas em um MP4 e permite conferir o resultado antes de publicar.

<p align="center">
  <img src="tests/fixtures/render_ref/aprovado/01.jpg" width="23%" alt="Abertura com a porta aberta de uma cela vazia">
  <img src="tests/fixtures/render_ref/aprovado/05.jpg" width="23%" alt="Um homem assustado com as mãos no rosto ao lado de uma porta azul">
  <img src="tests/fixtures/render_ref/aprovado/09.jpg" width="23%" alt="Uma senhora explica o aviso Nale Ba, volte amanhã">
  <img src="tests/fixtures/render_ref/aprovado/13.jpg" width="23%" alt="Uma criatura aparece sob o título A Voice You Love">
</p>

*Quadros de referência usados nos [testes visuais](tests/fixtures/render_ref/). A demonstração usa imagens provisórias. A narração é silenciosa, mas o vídeo pode incluir trilha e efeitos sonoros.*

## Gere seu primeiro vídeo sem usar APIs

Você precisa de Git, Python 3.10 ou superior, [uv](https://docs.astral.sh/uv/getting-started/installation/) e [FFmpeg](https://ffmpeg.org/download.html) com `ffprobe` e suporte a legendas ASS. Os comandos usam Bash no Linux. A instalação baixa dependências. Depois disso, a demonstração roda sem rede, sem arquivo `.env` e sem credenciais.

```bash
git clone https://github.com/oitodigitosdev/dramaMuse.git
cd dramaMuse
uv lock --check
uv sync --frozen --extra test
.venv/bin/dramamuse --help
```

Use uma pasta nova para cada execução. Assim você pode repetir o teste sem misturar os arquivos de dois episódios.

```bash
saida=$(mktemp -d)
.venv/bin/dramamuse --out "$saida" --dry-run
video=$(find "$saida" -maxdepth 2 -name short.mp4 -print -quit)
test -n "$video" && echo "$video"
```

Abra o MP4 no caminho impresso para conferir a montagem e o tempo das legendas. Para inspecionar o mesmo vídeo, continue no mesmo terminal e passe a **pasta do episódio** ao verificador.

```bash
episodio=$(dirname "${video:?MP4 ausente. Confira a saída da geração.}")
.venv/bin/dramamuse --verificar "$episodio"
```

**O resultado esperado da demonstração é `REPROVADO` (código 1).** O render gera um MP4, mas a simulação não tem narração real nem avaliação editorial válida. O verificador mostra o valor encontrado e o esperado em cada checagem. Se a geração falhar antes de imprimir o caminho do MP4, confira o erro de geração antes de prosseguir.

## O que abrir na pasta do episódio

| Arquivo | O que conferir |
| --- | --- |
| `roteiro.json` | A sequência de cenas e o texto da narração. |
| `legendas.srt` e `legendas.ass` | Os tempos das falas e a apresentação das legendas. |
| `short.mp4` | O vídeo montado. |
| `prova.jpg` | Uma seleção de quadros para revisão visual rápida. |
| `verificacao.json` | O resultado de cada checagem e a identificação do vídeo verificado. |

Os dois últimos arquivos são produzidos por `--verificar`. Se você editar ou substituir o MP4, rode a verificação de novo. A publicação confere se o SHA-256 do vídeo corresponde ao arquivo aprovado.

## Da premissa à publicação

- **História.** Use `--tema` para indicar uma premissa ou `--avulso` para partir de um roteiro em Markdown. Sem esses argumentos, a geração padrão cria um avulso do dia.
- **Montagem.** O formato do roteiro e o estilo visual são escolhas separadas. O padrão visual é Dossiê (`dossie`). Também é possível usar Animado (`animado`), Ficha (`ficha`), Atlas (`atlas`) e Roleta (`roleta`). Veja as [opções de seleção e rotação](AGENTS.md#templates-de-vídeo).
- **Revisão.** O [verificador](src/dramamuse/verificar.py) aplica as regras do [contrato](src/dramamuse/contrato.py). A aprovação local não envia o vídeo a nenhuma rede.

> [!WARNING]
> Remover `--dry-run` pode gerar [custos de API](docs/gastos.md). A publicação via Buffer é uma operação separada na CLI. Até um rascunho envolve serviços externos. Mantenha as credenciais fora do Git.

## Desenvolvimento

Para contribuir, crie uma branch a partir de `origin/staging` e abra o pull request para `staging`. A branch `main` acompanha a produção.

```bash
.venv/bin/pytest -q
```

A suíte padrão exclui os testes marcados como `slow`. Para validar mudanças de render com mídia real, rode também `.venv/bin/pytest -q -m slow`.

Consulte o [código da CLI](src/dramamuse/cli.py), o [pipeline de geração](src/dramamuse/pipeline.py) e o [guia de CI, instalação e rollback](DEPLOY.md).

## Rotação de vídeos e roteiros

Por padrão o app continua em Dossiê e Espelho. Para alternar os cinco vídeos e os cinco formatos autorais, use estas variáveis no ambiente do job. Remova antes qualquer escolha fixa.

```sh
unset DRAMAMUSE_TEMPLATE DRAMAMUSE_ROTEIRO
export DRAMAMUSE_TEMPLATES_ROTACAO=dossie,animado,ficha,atlas,roleta
export DRAMAMUSE_ROTEIROS_ROTACAO=sobreviva,top5,duelo,pesadelo
```

A escolha prioriza o formato menos usado no turno nos últimos 14 dias. O desempate usa o total e a ordem configurada. O vídeo limita os roteiros elegíveis. A retomada conserva as duas escolhas. O job com `--modelar` cria uma história original para os formatos autorais. Inclua `espelho` na segunda lista para intercalar referências no Dossiê e no Animado.

O relatório de desempenho mostra as medianas de visualizações, tempo assistido e retenção por combinação de vídeo e roteiro em cada rede. A comparação entre roteiros exclui os casos em que só havia uma opção compatível.

O job só envia à agenda o episódio aprovado por `--verificar`. A publicação automática depende de `DRAMAMUSE_AUTO_AGENDAR=1` e, por padrão, de três liberações consecutivas por composição. Cada recusa reinicia apenas o contador da composição afetada. Uma nova tentativa respeita o horário já registrado em `publicacao.json`.

## Teste offline

Valide os cinco roteiros e exporte um deles para o CLI.

```sh
.venv/bin/python scripts/piloto_roteiros.py validar piloto/roteiros/*.json
.venv/bin/python scripts/piloto_roteiros.py exportar piloto/roteiros/r5_atlas.json --saida out/r5.md
testa --local -C "$PWD" -- env DRAMAMUSE_T2_SO_PROPS=1 DRAMAMUSE_ROTEIRO=sobreviva DRAMAMUSE_TEMPLATE=atlas .venv/bin/dramamuse --avulso out/r5.md --dry-run --out out/teste-r5
```

| Roteiro | DRAMAMUSE_ROTEIRO | DRAMAMUSE_TEMPLATE |
|---|---|---|
| R1 Você sobreviveria? | sobreviva | dossie, ficha ou roleta |
| R2 Top 5 | top5 | dossie ou animado |
| R3 Duelo | duelo | dossie ou animado |
| R4 Pesadelo | pesadelo | animado |
| R5 Atlas | sobreviva | dossie ou atlas |

R5 usa a variante de R1 com gancho `atlas` e fecho `ordem`.
Os cinco templates usam a mesma CLI. Os scripts abaixo testam as composições isoladamente.
No T5 a roda revela a criatura do roteiro aprovado. A escolha fica em `t2/roleta.json`.

```sh
.venv/bin/python scripts/piloto_ficha.py --dry-run --so-props --saida out/ficha
.venv/bin/python scripts/piloto_atlas.py --roteiro piloto/atlas_exemplo.json --dry-run --so-props --saida out/atlas
testa --local -C "$PWD" -- .venv/bin/python scripts/piloto_recortes.py --roteiro piloto/roleta_minimo.json --dry-run --so-props --saida out/roleta
```

O modo `--dry-run` gera material de teste que reprova na verificação para publicação.
Para medir a montagem do T1 com FFmpeg, defina `DRAMAMUSE_SEGMENTOS_SEM_PERDA=1` no comando de geração.
Essa opção usa mais disco temporário e preserva a configuração do encode final. O tempo depende das imagens e da máquina.
