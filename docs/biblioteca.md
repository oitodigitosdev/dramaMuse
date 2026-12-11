# Biblioteca de assets do dramaMuse — desenho (2026-12-11, pedido do Marcos)

Problema: cada episódio gera tudo do zero e guarda em pasta temporária. Assets bons se perdem (a limpeza de 11/12 apagou mascote e SFX reais), personagem recorrente sai diferente a cada vez e o T2 cai em SFX sintético. O Marcos quer uma biblioteca que cresce a cada história, é reaproveitada pelos jobs e, quando couber, compartilhada entre templates (T1 dossiê, T2 animado, T3+), inclusive personagens, para coerência.

## Onde mora
- Raiz: `DRAMAMUSE_BIBLIOTECA` (padrão `/projetos/dramaMuse-dados/assets/biblioteca`). Pasta protegida (`NAO-APAGAR.md`); nenhuma limpeza mexe nela. Cópia de segurança no PC em `~/dramamuse-assets/biblioteca`.
- Fora do git: o repo é público e SFX do Pixabay não podem ser redistribuídos como arquivo solto. Código e formato no repo; arquivos na pasta de dados.

## Estrutura
```
biblioteca/
  NAO-APAGAR.md
  catalogo.jsonl        # uma linha por asset (fonte da verdade)
  usos.jsonl            # append-only: {id, episodio, template, quando}
  sfx/<id>.<ext>
  ambientes/<id>.<ext>
  personagens/<id>/<pose>.png   # pose "base" obrigatória
  objetos/<id>.png
  fundos/<id>.png
  mascotes/<id>/<pose>.png
```

## Entrada do catálogo
```json
{"id": "latido_cao_pequeno", "tipo": "sfx|ambiente|personagem|objeto|fundo|mascote",
 "estilo": "neutro|t2_recorte|xilogravura", "templates": ["animado", "dossie"],
 "tags": ["dog", "bark"], "nomes": ["dog", "Canelo"], "descricao": "texto/prompt do sujeito",
 "arquivos": {"base": "sfx/latido_cao_pequeno.mp3"}, "sha256": {"base": "..."},
 "origem": {"fonte": "pixabay|runware|piloto|manual", "pagina": "...", "autor": "...",
            "licenca": "...", "prompt": "...", "modelo": "...", "seed": 123},
 "duracao_s": 1.2, "criado_em": "ISO", "criado_por": "episodio ou importacao",
 "qa": {"aprovado": true, "nota": "..."}}
```
- Áudio exige `origem.pagina`, `origem.autor` e `origem.licenca`: o catálogo é a proveniência e substitui `sfx_fontes.json`. **Página e autor precisam ser conhecidos**: áudio só com autor/página “desconhecido” (caso do piloto El Silbón) não entra como utilizável. Mixagens (`*_mix.wav`) nunca entram como SFX. `--importar-piloto` por isso importa só mascote, personagens, objetos e fundos, e relata os WAVs pulados.
- **Segurança de caminhos**: `arquivo` do manifesto precisa ser relativo e resolver (inclusive symlink) dentro de `--pasta`; caminho absoluto, `..` ou symlink para fora é recusado. Na leitura, `caminho()`/`verificar()` só abrem arquivo que resolve dentro da raiz da biblioteca.
- Id repetido com sha igual é no-op; com sha diferente é erro (nunca sobrescreve). O append no catálogo termina a última linha com `\n` antes de escrever, para uma linha truncada não colar na entrada nova. `verificar()` reporta linha corrompida como erro (`ok=false`).
- `estilo` decide o compartilhamento: áudio é `neutro` e serve a todos os templates; imagem só é reutilizada por template do mesmo `estilo`. Um personagem pode ter variantes por estilo com os mesmos `nomes` (ex.: `abuela__t2_recorte` e `abuela__xilogravura`), o que dá coerência entre templates.

## Módulo `src/dramamuse/biblioteca.py`
- `raiz()`, `carregar()` (linha corrompida é ignorada com aviso), `obter(id)`.
- `buscar(tipo, termos, *, estilo=None, template=None, contexto=None, limite=5)`: ranking determinístico token a token por tags/nomes/descrição/id; para `ambiente` o termo também casa pedaço do id separado por `_` (`floresta` em `amb_floresta_noite`), sempre abaixo de tag/nome (em SFX o pedaço do id não vale, para não trazer som incompatível como `cao` em `latido_cao`). `contexto` (palavras da frase) desempata e far/distant/away/miles puxam tags `distant/far` (sem essas palavras, o candidato distante é penalizado). Ignora candidato com arquivo ausente ou sha diferente e tenta o próximo; sem candidato válido, o T2 cai no banco sintético e registra o motivo em `fontes_audio.txt`.
- `importar(arquivos: dict[pose, Path], entrada: dict)`: valida, copia para a pasta do tipo, calcula sha256, grava no catálogo com trava (`fcntl.flock`) e escrita atômica. Id repetido com sha igual é no-op; com sha diferente é erro (nunca sobrescreve).
- `registrar_uso(id, episodio, template)`.
- `verificar()`: todo arquivo existe, fica dentro da raiz e bate o sha; todo áudio tem proveniência; linha corrompida do catálogo é erro.
- CLI `python -m dramamuse.biblioteca`: `--listar [--tipo T]`, `--verificar`, `--importar-manifesto <manifesto.jsonl> --pasta <dir>` (manifesto do downloader Pixabay: id, arquivo, titulo, pagina, autor, licenca, duracao_s, tags, tipo; `arquivo` relativo e dentro de `--pasta`), `--importar-piloto <pasta>` (semeia mascote, personagens, objetos e fundos; áudio do piloto não entra por falta de página/autor e é relatado).

## Uso no T2 (primeira integração)
1. **SFX**: os `gatilhos` do template mapeiam palavra inteira → tag; cada gatilho busca `tipo=sfx` com o contexto da frase. O efeito visual (rastro/flash do chicote, tremor, pulso dos olhos) e o volume vêm do **gatilho canônico** (`whip`, `bark`, `whistle`, ...), não do id do asset que tocou: trocar `whip` por `chicote` no catálogo não muda a cena. Sem resultado válido, cai no banco sintético como hoje e registra o fallback em `fontes_audio.txt`. A proveniência do `fontes_audio.txt` vem do catálogo; arquivo ausente ou com sha diferente do catálogo é ignorado.
2. **Ambiente**: `ambientes_por_fundo` mapeia `tipo_fundo` → tags (`crickets night`, `rain`, `wind`, `river`, `city night`, ...); busca `tipo=ambiente`. O mapa cobre planicie, cerca, fazenda, quintal, cidade, arvores/floresta, rio, pantano, caverna, casa/interior e amanhecer; tipo sem entrada também é buscado no catálogo pelo próprio nome. Todo episódio tem cama de ambiente quando a biblioteca tiver um compatível.
3. **Personagens/objetos/monstros**: o prompt do diretor (`templates/animado.py`) recebe a lista resumida da biblioteca com `estilo=t2_recorte` (id + nomes + descrição, no máximo ~60, priorizando os que casam com o roteiro). O diretor pode marcar um asset com `"biblioteca": "<id>"` para reutilizar sem gerar imagem. Asset novo gerado e aprovado no QA entra na biblioteca ao fim do episódio (`origem.fonte=runware`, prompt, modelo, seed, `criado_por=<slug>`).
4. **Mascote**: vira `tipo=mascote` (`mascote_menino`); o template aponta para a biblioteca, e `DRAMAMUSE_T2_MASCOTE_DIR` continua como sobrescrita.
5. Cada asset usado gera uma linha em `usos.jsonl`. O T2 registra ao fim do episódio (fora do dry-run) os SFX, ambientes e o mascote da biblioteca que tocaram; falha ao registrar vira aviso e não derruba o episódio.

## Fora deste PR
- Integração do T1 (xilogravura) e dos T3+: o formato já comporta; entra depois.
- Backup automático PC↔VPS: é cron e pede ok do Marcos.

## Ajustes da implementação (2026-12-11)

- `--importar-piloto` importa todo `mascote/*.png` cujo nome não contém `_raw`. A pasta
  real do piloto tem, além das 9 poses canônicas, `base_0.png`, `base_1.png` e
  `teste_pavor.png`: elas entram como poses extras (`base_0`, `base_1`, `teste_pavor`).
- Os ids de SFX importados de um manifesto do Pixabay vêm do id/manifesto (`bark`, `whistle`, ...), não do arquivo original. O gatilho legado do template continua casando com o id do catálogo.
- `--importar-piloto` não importa áudio: os WAVs do piloto não têm página nem autor próprios, então ficam de fora e são relatados. Só mascote, personagens, objetos e fundos entram.
- Imagens da pasta do piloto: ids `abuela`, `cachorro` e `silbon*` viram `personagem`;
  `saco_ossos`, `osso`, `pegadas` e qualquer arquivo sem `__` fora dessa lista viram
  `objeto`; `bg_*` viram `fundo`. `cachorro_corre.png` (sem `__`) é um objeto próprio,
  como manda a regra do prefixo antes de `__`.
- `buscar()` só devolve assets com sobreposição > 0; sem resultado o T2 usa o
  comportamento antigo (banco real/procedural) e registra o fallback em `fontes_audio.txt`.
- No T2, o ambiente pela biblioteca é resolvido quando a cena não traz `ambiente`
  explícito (o caminho normal vem de `ambientes_por_fundo` → tags → `tipo=ambiente`).

## Reuso de personagens, objetos e monstros no T2 (item 3)

- **Prompt do diretor** (`templates/animado.py`): quando a biblioteca existe, o
  prompt leva um bloco `REUSABLE LIBRARY` com até 60 entradas de
  `personagem`/`objeto` de `estilo="t2_recorte"`. A ordem é: resultados de
  `biblioteca.buscar` com as palavras do roteiro (título + falas) e depois os
  ids mais usados em `usos.jsonl`. Cada linha mostra id, `nomes` e descrição
  curta. O diretor reutiliza marcando o asset do mínimo com
  `"biblioteca": "<id>"`; `id`, `papel` e `nomes` continuam sendo do episódio.
  Biblioteca vazia ou ausente: o prompt fica como antes.
- **Validação do mínimo** (`scripts/piloto_recortes.py`): id inexistente, de
  outro `estilo` ou de tipo incompatível gera **aviso** e o asset é gerado
  normalmente; nunca derruba o episódio.
- **Imagens**: asset com `biblioteca` válido copia os arquivos da biblioteca
  (pose `base` e as poses que existirem) para `img/` em vez de chamar o
  Runware; poses que faltarem são geradas e depois anexadas ao **mesmo id**
  (`adicionar_pose`). Cada reuso entra em `usos.jsonl` e o resumo do episódio
  conta `imagens_reutilizadas` (essas custam zero; o `custo_runware` só vê o
  que foi gerado).
- **Fim do episódio**: com o QA de enquadramento ok (não há QA de estilo no
  código hoje), cada recorte e fundo NOVOS gerados entram no catálogo com
  `tipo=personagem|objeto` (`papel` monstro também é `personagem`),
  `estilo="t2_recorte"`, `templates=["animado"]`, tags/nomes/descrição do
  asset, `origem={fonte:"runware", prompt, modelo}` e `criado_por=<slug do
  episódio>`. Fundos entram como `tipo=fundo` com tag do `tipo_fundo`. Falha de
  importação (id repetido com sha diferente, catálogo ilegível) vira aviso.
  Dry-run, placeholders e imagens reaproveitadas do cache do próprio episódio
  não são importados como novos.

## Variante de template (T1 xilogravura) — fora deste PR

O mesmo personagem pode ter uma variante por template com **os mesmos
`nomes`** e outro `estilo`: `abuela` (`t2_recorte`) e
`abuela__xilogravura` (`xilogravura`). O diretor do T2 só vê `t2_recorte`
(`buscar(..., estilo="t2_recorte")`), então não cruza estilos por acidente.
Para o T1, o diretor daquele template cria a variante com os mesmos `nomes`,
`tags` e `descricao`, `tipo` igual e `estilo="xilogravura"`, e usa
`"biblioteca": "abuela__xilogravura"` no asset do mínimo dele. A
implementação no T1 fica num PR próprio.
