# T2 Animado — regras do template

O que era direção escrita à mão no `piloto/silbon.json` agora mora em dois lugares:

- `piloto/template_animado.json`: tudo o que é igual em todo episódio da série
  (voz, música, SFX, ambientes, mascote, legenda, prompts, ritmo, composição);
- `scripts/piloto_recortes.py`, seção “template do T2 e diretor automático”:
  transforma o roteiro mínimo do episódio nas mesmas props ricas da v4.

O roteiro do episódio traz só o que é dele. O formato rico antigo continua
aceito: campo manual presente sempre vence o padrão (o diretor só roda no
formato mínimo).

## 1. Configuração (`piloto/template_animado.json`)

| chave | conteúdo |
| --- | --- |
| `voz` | `provedor` (`edge` ou `gemini`), `voz`, `ritmo`, `estilo`. Padrão: Edge `en-US-ChristopherNeural`, ritmo `-15`. Com `provedor: gemini`, o áudio sai de `dramamuse.tts_gemini` com a voz de `voz.gemini.voz` e o modelo efetivo de `GEMINI_TTS_MODELO` (ou o padrão do provedor). As palavras vêm do Whisper (`dramamuse.alinhamento.alinhar_palavras`); sem Whisper, cai na distribuição estimada. O template seleciona o provedor. |
| `musica` | `pasta`, `faixa` padrão, `volume`, `ducking` (sidechain sob a voz), fades e transição. |
| `sfx` | `pasta`, `licenca`, `mapa` som → arquivo + corte máximo, `ambientes`, `normalizacao` (LUFS/TP/LRA/silêncio/fade), `volumes_db`, `gatilhos`, `som_distante` e `som_do_objeto`. |
| `ambientes_por_fundo` | ambiente padrão por `tipo_fundo`, em tags do catálogo (`planicie`/`cerca`/`fazenda`/`quintal` → `crickets insects night`; `cidade` → `city night`; `arvores`/`floresta` → `forest night`; `rio` → `river water`; `caverna` → `cave dripping`; `casa`/`interior` → `empty house room tone`; `pantano` → `swamp frogs night`; `amanhecer` → `wind howling`). A cena pode sobrescrever com `ambiente`; `"nenhum"` desliga. |
| `particulas_por_fundo` | partículas padrão por `tipo_fundo`. |
| `grama_por_fundo` | `tipo_fundo` de exterior com grama (`planicie`/`cerca`/`fazenda`/`amanhecer`): `grama_frente` automática. |
| `reflexo_por_fundo` | `tipo_fundo` molhado (`cidade`): sombra de contato forte + reflexo da figura no asfalto (sem grama). |
| `luz` | cor/raio do brilho e cor por fundo. O `luz: {x, y}` do asset de fundo vira `brilho` sempre que o fundo aparece. |
| `mascote` | pasta das 9 poses, `poses`, `por_pose`, `por_expressao`, altura, y e pose/expressão por `momento`. |
| `legenda` | faixa de rosto que faz a legenda subir e as duas alturas (0,86 e 0,14). |
| `prompt_estilo` | prefixo dos fundos, prefixo dos recortes e negativo. |
| `ritmo` | plano mínimo/máximo (2,5/4,5 s), enquadramentos, transições, `max_preto` (2), entrada por tipo, sequência de câmera, intensidade por momento, alturas por papel, y do chão, verbos de queda, `troca_pose_s` (6) e `gancho` (quadro escuro + snap zoom do 1º plano). |
| `composicao` | vagas de x para as figuras e do mascote; x do monstro em silhueta. |
| `insercao` | largura do cartão, largura/duração da ficha (3,5 s), janela de palavras, `margem_segura` (0,06) e `fonte_minima_px` (40) do bilhete. |
| `gancho` / `fim` | close no rosto do mascote no 1º plano; vinheta, rosto em `sobre_escuro`, `caveira_s` (0,4) e `loop_s` (0,4) no fim. |
| `pronomes` | pronomes que só valem como nome quando o papel é `monstro`. |

## 2. Roteiro mínimo do episódio

```json
{
  "formato": "minimo",
  "assets": [
    {"id": "lechuza_corpo", "tipo": "recorte", "papel": "monstro",
     "nomes": ["Lechuza", "owl"], "sujeito": "..."},
    {"id": "bg_quintal", "tipo": "fundo", "papel": "fundo",
     "tipo_fundo": "quintal", "luz": {"x": 0.82, "y": 0.6}, "sujeito": "..."}
  ],
  "cenas": [
    {"id": "l01", "fala": "...", "fundo": "bg_quintal", "presentes": [],
     "mascote": {"pose": "parado", "expressao": "medo"}, "momento": "gancho"}
  ]
}
```

- Asset: `id`, `tipo` (`fundo`/`recorte`), `sujeito`, `papel`
  (`monstro`|`personagem`|`animal`|`objeto`|`fundo`), `nomes` (palavras da fala
  que se referem a ele) e `tipo_fundo` nos fundos. Pronomes em `nomes` só valem
  para o monstro.
- Opcionais de asset (âncora, não direção de cena): `segura` (objeto na mão,
  ex. `"chicote"`), `ficha` (título/subtítulo/linhas da ficha), `poses` (ver v6),
  `acoes`, `luz`, `altura`, `y`, `chao`, `deitado`, `anim`, `mao`, `plano`.
- Cada cena define `fala`, `fundo` e `presentes` (ids das camadas). `momento` é
  opcional (`gancho`|`normal`|`tensao`|`revelacao`|`pausa`|`fim`).
  `ambiente` é a única sobrescrita de som permitida.
- A primeira cena e pelo menos metade das cenas, arredondada para cima,
  devem ter um objeto `mascote`. O template fornece pose e expressão quando
  faltam no objeto. Com `null` ou sem o campo, o mascote fica fora da cena.
- O pipeline usa `piloto/template_animado.json` do checkout e salva o roteiro
  mínimo sem o campo `template`. No piloto avulso, um `template` relativo é
  resolvido a partir da pasta do roteiro.
- O asset do monstro com sufixo `_rosto` não se lista em `presentes`: ele entra
  sozinho na cena `fim`.

## 3. Diretor automático

### Monstro

- Até a cena `revelacao` ele só aparece em `silhueta: true`
  (`plano: fundo_longe`, `z: -1`, `entrada: surge`) e entra na palavra de um
  dos seus `nomes`.
- Na `revelacao`: transição `flash`, `entrada: pop`, `tremor` em `t = 0` e
  `pulsa_olhos` na primeira palavra de `nomes` (ou no primeiro gatilho de som
  da cena).
- Sem cena marcada, a revelação é a primeira cena, depois de 40% das palavras,
  com menção ao monstro ou gatilho de som.

### Ninguém aparece antes de ser chamado

- Camada de `personagem`/`animal`/`objeto` que não estava na cena anterior
  entra em `aparece_na_palavra` = primeira menção de um dos seus `nomes`.
- Sem menção, entra no início da cena.
- Camada que já estava na cena anterior continua com `entrada: nenhuma`.
- Menção aceita plural e possessivo simples (`bones`, `Silbón's`).

### Entradas

- Pessoa ou animal parado: `pop`.
- Mascote andando/correndo: `entra_esq`/`entra_dir`, do lado oposto ao que ele
  olha (`olhando: dir` → entra pela esquerda).
- Objeto com verbo de queda (`fall/fell/drop/dropped` na fala): `cai`.
- `surge` fica só para `fundo_longe` (silhueta e rosto do fim).

### Som e imagem

- Todo gatilho da fala gera o SFX na palavra (com `ocorrencia` para repetições).
- Palavra de assobio na mesma frase de `far/distant/away` vira `whistle_far`.
- Efeitos visuais do gatilho:
  - `whip` e alguém com `segura: "chicote"` → `rastro_chicote` nesse asset +
    `flash`;
  - `bark` e um animal presente → a camada do animal fica com `anim: treme`;
  - `thump` → `tremor`;
  - `whistle` perto e monstro visível → `pulsa_olhos` no monstro.

### Composição

- `x` das figuras: vagas 0,18/0,34/0,5/0,66/0,82, escolhidas por permutação até
  zerar cruzamentos de rosto (usando `avisos_cruzamento` como medida) ou chegar
  ao mínimo.
- Mascote no terço oposto ao da maior figura (0,25 ou 0,75).
- Animal que ainda cobriria o rosto do mascote vai para `z: -1`.
- `y` = chão (0,96; monstro 0,98) para figuras com `chao`. A composição é refeita
  nas props com o aspecto real dos PNGs (`composicao_auto`).

### Câmera, planos e transições

- Planos automáticos de 2,5–4,5 s, cortando em início de palavra após pontuação.
- Câmera pela rotação da config, sem repetir o mesmo `mov` em cenas seguidas.
- Transições pela rotação; `preto` só em cena `pausa`, no máximo 2 por episódio;
  a revelação usa `flash`.
- `pausa` zera a música (e o ambiente, salvo sobrescrita).

### Gancho e fim

- 1º plano do episódio: `close` no rosto do mascote em pavor.
- Gancho (v7): o frame 0 **já é** o close do mascote, em snap zoom 1,35 → 1,0 em
  10 frames com tremor, e o `whistle` perto e alto no instante 0. Nada de tela
  preta no começo (derrubava a retenção).
- Cena `fim` (ou a última): `vinheta_fecha`, composição fixa da caveira (abaixo),
  `pulsa_olhos` e `loop_s: 0,4`. Depois da fala: 0,4 s de caveira e só então o
  loop.
- **Loop exato (v7)**: os últimos `loop_s` congelam o 1º quadro do vídeo (a 1ª
  cena no frame 0, com o zoom 1,35 do gancho) — a mesma imagem, pixel a pixel.
  O `whistle_far` final decai por cima e emenda no assobio do início.
  As props levam `loop: {cena, frame}` e o kit desenha com `Freeze`.

### Brilho

- `luz: {x, y}` do fundo vira `brilho` em todas as cenas com esse fundo; a cor
  sai de `luz.cor` ou de `luz.cor_por_fundo` (a cidade usa o poste `#ffd27a`).
- O `brilho` é desenhado **dentro** do transform da câmera, no espaço da imagem
  de fundo (atrás de `meio`/`frente`): acompanha zoom e pan e nunca cobre figura.

### Inserções

- Ficha do monstro na 1ª menção que não está no último terço da fala: até 3,5 s,
  60% de largura, imagem do `_rosto` (ou do corpo). Plano de papel envelhecido
  (bege manchado, bordas irregulares, título serifado; sem HUD de jogo).
- O bilhete continua opcional no roteiro rico e **só é desenhado se couber**:
  inteiro na área segura (margem de 6%), com fonte ≥ 40 px, nenhuma linha
  passando da largura e sem cobrir rosto. Senão é descartado e a legenda carrega
  a fala, com aviso no log.

## 4. Como rodar

```bash
python3 scripts/piloto_recortes.py --roteiro piloto/silbon_minimo.json \
  --saida /tmp/out --dry-run --so-props
```

O dry-run usa placeholders (Pillow), silêncio com tempos estimados e o banco de
SFX procedural: nenhuma rede, nenhum gasto. Os números do diretor
(planos, média, monstro antes da revelação, cruzamentos, SFX e transições) saem
no stdout.

### Enquadramento e QA (vale para qualquer episódio)

- `piloto/enquadramento.py`: função única. O Python calcula `zoom_ini`/
  `zoom_fim`, `foco_*_ini`/`foco_*_fim`; o kit só interpola (não recalcula
  movimento). O ponto de foco cai no centro horizontal e em 40% da altura da
  janela; a janela nunca encosta na borda do fundo (tremor/punch/parallax usam
  a sobra de escala de 1,08).
- Close/detalhe no rosto: centro dos 30% de cima da caixa do alvo. Se o alvo
  ainda não entrou, o plano começa quando ele aparece; se o rosto não couber no
  fundo naquele zoom, o plano vira `geral`.
- Flash: 2 frames a 70% e queda em 6 frames; sobrepostos usam o máximo. No
  máximo 2 por cena (12 frames acima de 30% = 0,4 s).
- `piloto/qa_enquadramento.py` roda depois das props e falha se alguma regra
  quebrar (`--qa-aviso` só avisa). Com `--qa-frames N`, renderiza até N stills
  reais (um por plano) e mede borda preta, branco e quadro vazio, gravando
  `qa_frames.json` e `qa_frames.jpg` na saída. Em cada still, uma cópia recebe
  por cima as caixas de `caixa_no_quadro` de cada figura (nome e cor por
  figura), e a folha de contato dessas cópias sai em `qa_frames_caixas.jpg`
  (individuais em `qa_frames/caixas/`): é a conferência visual de que a caixa
  calculada bate com a figura desenhada.

## 5. Conversão do Silbón (v4 → mínimo)

| métrica | v4 (`silbon.json`) | mínimo (`silbon_minimo.json`) |
| --- | --- | --- |
| planos | 52 | 48 |
| média do plano | 2,98 s | 3,23 s |
| monstro antes da revelação | 0 | 0 |
| cruzamentos de rosto | 14 | 8 |
| SFX | 17 | 20 |
| transições | corte 10, whip_dir 3, preto 2, flash 2 | corte 5, whip_esq 3, flash 4, whip_dir 3, preto 2 |

Diferenças que restam (e por quê):

- **Planos**: a v4 cortava alguns planos extras no meio de cenas longas
  (`planos` manuais em s01/s02/s07b/s08/s11/s12/s13b); o automático corta só em
  pontuação, então a média sobe de 2,98 s para 3,23 s (dentro da meta ≤ 3,5 s).
- **SFX**: o gatilho pega toda palavra mapeada (por exemplo `dog` e `barking`
  viram dois `bark` em s03; `whip` e `cracked` viram dois `whip`), enquanto a v4
  escolhia um só. Continua dentro do desenho (todo gatilho gera som).
- **Transições**: a rotação usa também `whip_esq`, que a v4 não usava.
- **Ambiente**: fundos sem `tipo_fundo` mapeado (árvores, amanhecer) ficam sem
  ambiente; a v4 pedia `vento` à mão em s09/s11/s13/s13b (o mínimo marca
  `ambiente: vento` nessas cenas para preservar o som).
- **Ficha**: a menção de s01 é um pronome no fim da fala (fora da janela); a
  ficha entra na menção de s02, como na v4.
- **Corpo do monstro**: em s02 ele continua em silhueta (a regra proíbe corpo
  antes da `revelacao`), enquanto a v4 já mostrava o corpo ali.
- **Duplicatas**: a v4 tinha três camadas `osso` na mesma cena; o formato mínimo
  lista o asset uma vez (um osso por cena).

## 6. Regras da v6 (T2 Animado)

### Personagens com poses

- Um asset de `papel` `personagem`/`animal` pode declarar
  `poses: {"parada": "...", "acao": "...", "reage": "..."}` (sufixos de prompt)
  e `acoes: ["whip", "cracked", ...]` (verbos que disparam a pose de ação).
  Cada pose é gerada com o **mesmo `sujeito` base + o sufixo da pose** e salva
  como `<id>__<pose>.png`; a base `<id>.png` é uma cópia da pose `parada`, então
  o roteiro rico antigo continua funcionando.
- Escolha da pose pelo diretor:
  - `acao` quando a fala da cena tem um verbo de `acoes`; a troca acontece **na
    palavra** do verbo (como as camadas temporizadas);
  - `reage` em cena `tensao`/`revelacao`;
  - senão `parada`.
- Se a mesma figura ficaria mais de `ritmo.troca_pose_s` (6 s) na mesma pose, o
  diretor alterna `parada`/`reage` na palavra correspondente a 6 s.
- A troca viaja nas props como `camadas[i].trocas = [{src, em}]` (ver `em`
  absoluto); o kit mostra o PNG da última troca já ocorrida.
- Prompt da avó e do cachorro (`silbon.json`/`silbon_minimo.json`): o chicote da
  avó é sempre **aberto** (nada de laço fechado: o recorte preenche o miolo
  branco). Apague `<saida>/img/abuela.png` para regenerar a pose `parada`.

### Chão e movimento

- `grama_frente` é automática nos `tipo_fundo` de `grama_por_fundo`.
- Na cidade, em vez de grama: sombra de contato mais escura e reflexo leve da
  figura (espelhada, opacidade 0,12, blur 6 px) no asfalto molhado.
- O deslocamento do mascote acompanha o passo: a velocidade não depende da
  duração da cena (sem deslizar); o cachorro correndo levanta poeira atrás das
  patas.

### Câmera, rosto e planos longos

- `brilho` dentro da câmera, no espaço da imagem de fundo.
- Nenhum rosto pode ficar cortado pela borda do quadro entre 15% e 85% visível:
  ou aparece ≥ 85%, ou ≤ 15%. Fica fora da regra só o rosto que nem no melhor
  enquadramento passa de 15% (figura maior que a janela) — a partir da v7.1 é
  essa a isenção no diretor automático, não mais "cabe 85%". Em `close`/`detalhe`
  o enquadramento move o foco e abre o zoom até cumprir a regra; se abrir até
  ~1,0, o plano passa a ser `geral` (troca o plano, não só o foco). No roteiro
  rico dirigido à mão a isenção antiga continua.
- A composição evita vaga que corte a zona de rosto de pessoa/animal.
- Cena com mais de 8 s ganha um plano de **respiro** (v7, acima), sempre com
  conteúdo e longe dos eventos.
- QA (aviso) quando uma figura fica mais de 6 s na mesma pose.
- `deitado` tem altura mínima 0,55 e o diretor faz um plano `detalhe` nelas na
  palavra do nome delas.

### Tensão com a lanterna

- Em cena `tensao` com o mascote de pose `lanterna`: o feixe pisca (flicker
  determinístico) e o mascote treme de leve.

### QA (`piloto/qa_enquadramento.py`)

- Regras 1-4 continuam falhando o episódio. As da v6 saem como `qa: aviso:`:
  bilhete fora da área segura / linha mais larga que o cartão / altura que não
  cabe o texto, e rosto cortado entre 15% e 85%.

## 7. Regras da v7 (T2 Animado)

O episódio oficial é o formato mínimo (`piloto/silbon_minimo.json`); o roteiro
rico (`silbon.json`) fica só como referência e não passa pelo diretor.

### Respiro (diretor)

- O respiro nunca cai a menos de 1,0 s de um SFX, de um efeito, de uma troca de
  pose ou de um `aparece_na_palavra`.
- O alvo precisa ter conteúdo: mede o desvio-padrão (cinza) da região no PNG de
  fundo e exige > 25. A luz do fundo é o alvo preferido; senão, o diretor varre
  uma grade de centros no terço inferior e escolhe o de maior desvio (chão,
  cerca, mato — nunca céu ou área lisa). Sem alvo bom, **não há respiro**: os
  planos seguem sobre as figuras presentes.
- Respiro tem no máximo 2,0 s e é marcado com `respiro: true` (o QA isenta esse
  plano da regra de quadro vazio).
- O respiro se alinha ao início ou ao fim de um plano existente; o excesso vira
  corte normal (nada passa de 4,5 s).

### Ação em quadro (diretor + QA)

- Durante um efeito com `alvo` (`rastro_chicote`, `pulsa_olhos`, `tremor`), o
  plano ativo mostra ≥ 60% do alvo. Para pessoa/animal a medida é a **zona de
  rosto** (30% de cima da caixa): num close no mascote a avó pode ter 63% do
  corpo em quadro e o rosto cortado na borda — rosto é o que identifica quem
  age. Objeto/monstro continuam medidos pela caixa inteira.
- Se não mostra, o diretor parte o plano no instante do efeito: o trecho
  anterior mantém o enquadramento e o seguinte vira `medio` no alvo. Se nem o
  `medio` mostra ≥ 60%, o plano inteiro vira `geral`.
- Efeito com alvo que ainda não entrou é movido para a aparição (ou descartado).
- QA: efeito com alvo fora do quadro = **erro** (no corte, vale o plano que
  começa no instante do efeito, não o que termina).
- Figura que sai (`sai_na_palavra`): o plano seguinte mira outra figura presente
  ou fica com no máximo 1,5 s além da saída.
- QA: plano sem nenhuma figura e sem `luz` por mais de 1,5 s = **erro** (cenas
  sem figura nenhuma são escolha do roteiro; o respiro é isento).

### Caixa única e composição que cabe no 9:16 (v7.1)

- **Uma função só de caixa**: `enquadramento.caixa_no_quadro(item)` devolve
  `(x0, y0, x1, y1)` em fração do quadro, com a fórmula exata do kit
  (`Cena.tsx`/`Mascote.tsx`): âncora pelo centro da base, largura =
  `altura × aspecto × ALTURA/LARGURA` (1920/1080), espelhamento não muda a
  caixa. Diretor (`_caixa_geom`), enquadramento (`_caixa`) e QA (`enq._caixa`)
  passam só por ela. A largura da avó em s12 (altura 0,6, aspecto 0,559) é
  0,596 do quadro, não 0,335: sem o fator do quadro a caixa encolhia 44% e a
  sobreposição de rosto sumia do QA.
- **Cabe em 92% da largura, folga de 4%**: com 2+ figuras de pessoa na cena, a
  soma das larguras + folgas tem de caber em `composicao.largura_util` (0,92).
  Não cabendo, reduz a altura da **maior** figura primeiro (a largura é
  proporcional à altura), até o mínimo: adulto 0,42, mascote 0,26 (animal 0,24).
  Se nem todos os mínimos couberem (o cachorro é panorâmico, 733×614), as
  alturas voltam ao que eram e o quadro é das pessoas.
- Depois posiciona da esquerda para a direita, com o **mascote no lado oposto
  ao maior adulto**. `z`: camada de `plano: frente` desenha por cima (z 1);
  animal que cobriria rosto vai para `z: -1`.
- QA: sobreposição mascote × pessoa medida na **menor** das duas caixas (o
  mascote inteiro na frente da avó cobria 19% da caixa dela, mas 100% da dele):
  acima de 20% = **aviso**; rosto coberto = **erro**. Animal na frente que cobre
  rosto de qualquer figura = **erro**.
- `composicao_auto` viaja nas props de cada cena (antes não viajava e todo o QA
  da v7 passava em branco).

### Fim com a caveira

- Caveira com centro a 30% da altura e `altura` 0,40, 100% dentro do quadro.
- O menino embaixo: base a 0,96 e `altura` 0,34; vão mínimo de 4% da altura
  entre o queixo da caveira e o topo da cabeça dele.
- Câmera só em `geral` na cena do fim, com `push_in` leve (`fim.camera_*`).
- A luz amarelada embaixo da caveira e a chuva na frente continuam. O kit
  desenha uma sombra suave (cópia escurecida, deslocada e com blur), para a
  caveira não parecer adesivo.
- QA: caveira abaixo de 98% dentro do quadro ou encostando no menino = **erro**.

### Movimento do mascote (kit)

- Andar: balanço vertical de ±10 px a cada 0,3 s, rotação de ±2° e avanço
  proporcional ao passo (rápido no meio, quase parado no contato).
- Correr: balanço de ±14 px a cada 0,22 s, 6 linhas de velocidade translúcidas
  (opacidade 0,25) na metade de trás e tremor leve de câmera na cena.

### Escala pela fala

- Quando a fala da cena tem `huge`/`giant`/`enormous`/`longer`/`taller`/`bigger`
  (lista `escala.palavras`) a até 12 palavras do nome de um objeto presente, o
  objeto ganha +30% de escala (`escala.fator`).
- Objetos com `chao` ficam com a base no chão (y 0,95–0,98) e a `grama_frente`
  cobre a base: o saco de ossos não flutua mais. A grama entra também em cena de
  mata quando há objeto no chão.

### Ficha do monstro (kit)

- Bordas rasgadas por máscara SVG irregular, sombra projetada difusa, rotação de
  −2° e um prego no topo: parece um cartaz pregado na árvore.
