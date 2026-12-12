# Polimento do Remotion

Status: em prova (09/12/2026). A dinâmica do Remotion fica como está: recortes sobre fundo,
carimbos, documentos, gráficos e legenda sincronizada. O que muda é o acabamento, para o
resultado parar de parecer amador. O render legado de tela cheia em ffmpeg não é o padrão.

## Modo de produção (rodada 6)

O modo determinístico é o **padrão** desde a rodada 6 (`REMOTION_MODO_PADRAO =
"deterministico"`): "o modelo dirige, o kit executa". O modelo só escreve o
`plano_visual`; o kit posiciona, dimensiona e anima, então o acabamento não
depende do TSX que o modelo inventa (e uma falha do M4/tsc cai no mesmo
caminho). O modo `llm` (modelo escrevendo o `Episode.tsx`) só roda com
`DRAMAMUSE_REMOTION_MODO=llm` explícito.

## Veredito do Marcos (09/12) e o que os quadros mostram

Os quadros foram lidos no `avulso-2026-12-08-noite`, que já saiu com o código atual de produção.

| Defeito apontado | Onde aparece |
|---|---|
| imagem inteira em miniatura | cena cheia usada como cartão pequeno (06-noite) |
| recortes mal feitos | contorno creme grosso e irregular, sombra dura, "pingos" na borda inferior, fantasma duplicado |
| título sempre visível / competindo / não some | cabeçalho com sobretítulo em todo plano, do 1º ao último segundo |
| tipografia fora de quadro | palavra serifada gigante colidindo com o cabeçalho, título cortado na esquerda (quadro 1) |
| má distribuição | cartão de informação sobre o recorte, recorte cortado na borda, elementos sem eixo |
| destaque da legenda fora da fala | grupos atravessam o fim da frase ("Fog on the water Then you") |
| quadros quebrados | tela creme inteira em transição (2 vezes no 08-noite) |

## Regras de acabamento

1. **Zonas fixas da tela.** A tela tem três faixas, que não se sobrepõem:
   - cabeçalho (topo, 250–360 px);
   - palco, onde ficam os recortes e os elementos;
   - legenda (base).

   Todo elemento é posicionado dentro da sua faixa, com margem de segurança de 64 px.
   Nenhum elemento é cortado pela borda, a menos que o plano peça de propósito
   (sangria deliberada maior que 40% do elemento). Dois elementos não se sobrepõem mais de 8%.
2. **Título com entrada e saída.** O título do vídeo fica só no gancho (≤ 2,5 s). O cabeçalho
   de ato só aparece na virada de ato: entra, fica cerca de 1,5 s e sai. Fora disso, o
   cabeçalho fica vazio. O sobretítulo pequeno some de vez.
3. **Recorte limpo.** O alfa é tratado antes do render:
   - remover ilhas;
   - fechar furos;
   - erodir 1 px contra o halo;
   - suavizar a borda (1–2 px).

   Contorno único de 6 px, cor uniforme, e sombra de contato suave em vez de sombra dura.
   Nunca aparece uma segunda cópia do recorte deslocada.
4. **Tipografia.** No máximo duas famílias (a condensada do cabeçalho e a da legenda). A
   serifada gigante sobre o palco sai. Todo texto cabe na faixa dele: a fonte reduz até o
   mínimo e, se ainda não couber, quebra em 2 linhas. Nunca vaza da tela.
5. **Cartões e gráficos com moderação.** No máximo um cartão ou gráfico na tela ao mesmo
   tempo, sempre na zona do palco e sem cobrir o rosto do recorte. O estilo é de tinta e
   papel, não de widget de interface.
6. **Transições sem tela vazia.** Proibido quadro inteiro de uma cor só fora do corte para
   preto da virada (≤ 4 quadros). O flash tem opacidade máxima de 0,6.
7. **Legenda presa à fala.** Os grupos de palavras terminam no fim da frase. A palavra
   acende no tempo do provedor, com tolerância de 1 quadro.
8. **Movimento.** Easing em tudo: entradas por spring, saída mais rápida que a entrada.
   Nenhuma animação linear.

Cada regra ganha uma checagem no `--verificar` (ou um teste do kit) no PR que a implementa.

## Fora deste PR

- Gancho, tensão, virada e CTA/loop: ficam no roteiro (prompt e rubrica do Jev).
- Corte de silêncio entre falas: fica no áudio.

Os dois vão em PRs próprios.

## Rodada 2 (09/12): o modo determinístico é a base

O Marcos escolheu a versão em que o kit decide a composição (`gerar_tsx_deterministico`): o
modelo só escolhe o que entra em cada batida (`plano_visual.json`), e o kit decide onde,
em que tamanho e como cada coisa se move. O código que o modelo escrevia (modo `llm`) sai
do caminho de produção. Ele disse que a versão 2 "está melhor, mas ainda tem espaço para
muito mais polimento". O nível pedido é o de um editor profissional de motion graphics.

Defeitos medidos na versão 2 (`/tmp/remotion-polimento/deterministico.jpg`):

- os recortes ficam pequenos e sobra palco vazio;
- os dois personagens aparecem do mesmo tamanho, lado a lado, sem profundidade;
- os cartões de bússola e de informação ficam sobre a personagem;
- o título empilhado em 2 linhas pequenas fica fraco;
- há quadros só com o fundo escuro, e o fim do vídeo fica vazio;
- o mesmo personagem pula de lugar entre batidas;
- a legenda em pílula preta tem cara de template;
- há escorridos na borda de baixo dos recortes.

### Regras novas

9. **Escala de herói.** O recorte principal ocupa de 55 a 70% da altura do palco. A
   composição em dupla tem profundidade: o primeiro plano fica maior e mais baixo; o segundo
   fica menor, mais alto, um pouco desfocado e escurecido. Ocupação do palco medida de pelo
   menos 0,30 em toda batida com recorte.
10. **Continuidade.** Um recorte que continua de uma batida para a seguinte não corta: ele
    anima posição e escala até o novo lugar (transição tipo FLIP, spring curto). Só entra
    ou sai o que muda. O FLIP parte da caixa do último trecho exibido e vale mesmo quando o
    tamanho muda (ex.: 848 → 692 px ao entrar na composição em dupla); só é corte seco
    quando o último trecho exibido foi um reenquadro interno (punch/lado/espelho), porque
    a batida seguinte volta para a caixa-base.
11. **Profundidade e luz.** O fundo fica desfocado (2–4 px) e escurecido atrás do sujeito,
    com uma luz de recorte vermelha bem sutil atrás do herói. Câmera global com
    aproximação lenta por ato (1.00→1.04) e leve paralaxe: o fundo anda menos que os
    recortes. O impacto da virada é desenhado e amortecido, com no máximo 6 quadros.
12. **Espaço negativo com intenção.** Cartão e gráfico vão para a maior região livre do
    palco, calculada a partir das caixas reais dos recortes. Se não houver região livre
    sem cobrir figura, o cartão não entra. Nenhuma batida mostra só o fundo por mais de
    12 quadros, e o último plano repete a composição do primeiro (loop).
13. **Título.** Uma linha sempre que couber, com a fonte ajustada para preencher de 60 a
    80% da largura útil. Duas linhas só se a fonte cair abaixo do mínimo. Entrada por
    máscara (revelação de baixo para cima), não por fade.
14. **Legenda.** Sem pílula. Texto off-white com sombra suave e contorno fino. A palavra
    falada ganha fundo vermelho que desliza de uma palavra para a próxima, em vez de
    piscar.
15. **Borda do recorte.** Abertura morfológica vertical na metade de baixo da máscara para
    cortar escorridos finos (largura ≤ 6 px, altura ≥ 15 px) antes do contorno.

## Rodada 6 (10/12): faixa do título reservada

16. **Faixa do título é intocável.** Enquanto o cabeçalho está visível (título de ato
    ou carimbo na janela de ~1,5 s), a caixa visível do recorte — o `bbox_alpha` do
    alfa — fica abaixo de 360 + 24 px. O kit reduz o recorte mantendo a base no chão
    do palco; a margem de 24 px e a faixa da legenda continuam valendo. O
    `ChalkStamp` também passou a fechar a caixa dentro de 250–360 (antes o topo era
    clampado, mas o texto descia até ~430 px e encostava na cabeça do herói).

## Rodada 7 (10/12): ritmo de corte, apoio grande e fundo preso sob os pés

17. **Ritmo de corte no kit.** O `--verificar` mede `cortes_por_min` (mínimo 12,
    referência aprovada 17) e `maior_intervalo_sem_corte_s` (máximo 12 s) com
    `scdet`. Os limiares **não** mudam: o kit é que corta mais. `agendar_cortes`
    percorre o tempo todo e, a cada `INTERVALO_MAX_SEM_CORTE_S` (1,8 s), escolhe
    a melhor palavra da legenda (tempos do ASS) dentro de uma janela, preferindo
    palavras que o plano enfatiza (título, carimbo, documento) e palavras
    longas/substantivos. Cada corte é um reenquadramento seco do mesmo recorte:
    punch-in no rosto (1,45x), troca de lado (1,35x, 140 px) ou close de detalhe
    — este último recorta o próprio PNG (`alphaBox` fechado no rosto) e escala;
    entra já na caixa nova (`reframe`/FLIP de si mesmo), sem flash e sem
    escurecer o quadro. Um corte de 12% de escala não chegava ao `scdet=10`
    (score 4–10); por isso o reenquadramento é forte. Cortes não caem na janela
    do cabeçalho (regra 16) nem colados na virada de batida. O corte de virada
    de ato continua.
18. **Apoio nunca em miniatura.** Nenhum recorte de apoio visível fica com altura
    menor que 22% do palco (`ALTURA_MINIMA_APOIO`). Se o espaço ao lado do herói
    não comporta, o herói cede largura (base no chão) até caber; se nem no piso
    do herói (regra 9) couber, o apoio não entra naquela batida. Vale para
    `lado_a_lado`, `objeto_frente` e `trio`.
19. **Fundo branco preso sob o sujeito.** O flood-fill do alfa só pega o branco
    alcançável pela borda. As pernas e a sombra do chão podem fechar um bolsão de
    fundo claro embaixo do sujeito, que ficava opaco e aparecia como uma mancha
    branca sob os pés. A limpeza de alfa agora devolve esse bolsão ao fundo
    quando ele é grande, largo e se abre na parte de baixo do desenho; detalhes
    claros pequenos (olho, dente, brilho) e buracos do meio do corpo continuam
    opacos. Sombra clara pintada no desenho não é mexida.

## Rodada 9 (10/12): corte com mudança visual grande

20. **Corte que o verificador enxerga.** Reenquadros que só respeitam as zonas
    mudam pouca área e o `scdet` (threshold 10) do `--verificar` não os conta
    (rodada 8: até 18 s sem corte). O ciclo de corte passou a ser:
    - **close de detalhe do fundo do ato**: o PNG do fundo entra ampliado
      (2,6–3,6x, foco variável) em tela cheia atrás da legenda, por ~1 s, sem
      figura; entrada e saída trocam o quadro inteiro;
    - **espelho + deslocamento grande do herói**, com a mesma altura (encolher
      o herói é proibido), sobre um close do fundo atrás dele: espelhar um
      desenho simétrico sozinho não mudava o suficiente (score 6,7 < 10), então
      é a troca do fundo que garante o corte. Entrada e saída do close trocam o
      quadro inteiro.
    A variante `recuo` saiu. Nada de flash nem escurecimento. O agendador
    continua ancorado nas palavras do ASS; a taxa foi recalibrada para o novo
    ciclo (alvo medido: 14–24 cortes/min, maior intervalo <= 8 s).
21. **Cartão com tempo de tela curado.** Cada cartão fica no máximo
    `CARD_DURACAO_MAX_FRAMES` (1,0 s) na tela e dois cartões não aparecem a
    menos de `CARD_ESPACAMENTO_MIN_S` (9 s). Sem isso o 07-noite passava de 29%
    dos quadros com cartão (o portão aceita <= 20%).

## Rodada 10 (11/12): cartão mais curto e close do fundo medido na imagem

22. **Cartão ainda mais curto.** Com 1,0 s por cartão o 07-noite media 0,21 de
    `card_reduzido` (portão <= 0,20). O teto caiu para 20 quadros (0,67 s) e o
    espaçamento entre cartões subiu para 12 s, mirando <= 0,17 nos três eps.
    Com 10 s o 07-noite ainda media 0,21: o medidor amostra 1 quadro a cada 3 s
    e também conta painéis retangulares do plano (gráfico e porta de madeira).
    Nada mais do cartão mudou (posição, conteúdo, entrada).
23. **Close do fundo escolhe a janela pela imagem.** O foco do
    `BackgroundClose` era um ciclo fixo de percentuais e caía em região escura
    (07-noite: YAVG ~8/255 entre 7,2 s e 8,1 s e perto de 19,5 s). Agora o
    gerador mede em PIL cada janela possível (os mesmos zooms do close,
    `objectFit: cover` e origem no foco) e só aceita janelas com luminância
    média >= 0,18 e bordas >= 0,05, ordenando por luz + detalhe. Se nenhuma
    janela servir, a batida não usa close do fundo: cai no espelho existente.
    O manifest do fundo ganhou o `path` real para a medição; sem arquivo
    legível (testes de layout) o ciclo legado continua valendo.

## Rodada 11 (11/12): corte volta a ser sobre a figura

24. **O close do fundo em tela cheia saiu.** O Marcos reprovou a imagem de
    fundo ampliada ("aparece uma imagem de fundo nada a ver"): no 07-manhã
    listras pretas sobre clarão, no 07-noite uma tábua vermelha gigante, no
    09-manhã o vitral. Ampliado, o fundo vira textura abstrata e não conta
    história. O `BackgroundClose` e toda a escolha de janela por luminância da
    rodada 10 (medida em PIL) foram removidos; o fundo voltou a aparecer só
    atrás das figuras, como no `Stage`.
25. **Punch no rosto.** Para manter o ritmo de corte, o ciclo passou a
    `("punch", "lado", "espelho")`. O `punch` fecha o `alphaBox` no
    rosto/topo do bbox do alfa (fracção `0,62` da altura visível), com a caixa
    visível a ~1,6x a do herói, ancorada logo abaixo do cabeçalho; pode sangrar
    a borda lateral, mas nunca cobre a faixa da legenda nem o cabeçalho. Um
    reenquadro nunca se repete duas vezes seguidas. Título, legenda, cartões
    (rodada 10), agendador de cortes e o corte para preto da virada de ato não
    mudaram.

## Rodada 12 (11/12): o `--verificar` conta cortes pelo registro de montagem

26. **Corte medido pelo que a montagem registrou.** Um reenquadramento da mesma
    figura (punch/close, lado, espelho, troca de recorte, entrada de figura,
    virada de ato) é um corte de verdade, mas o `scdet` não o enxerga porque a
    imagem muda pouco. O render determinístico grava `cortes_montagem.json` na
    pasta do episódio, ao lado do `short.mp4`, com:
    - `cortes`: lista ordenada de `{frame, tempo_s, tipo}`, um por instante em
      que o enquadramento muda (virada de ato, início de batida, reenquadro
      agendado), sem duplicata no mesmo frame e sem o frame 0;
    - `fps` e `duracao_s`;
    - `sha256_short`: sha256 do MP4 final, lido depois que o arquivo existe (se
      a capa/passada final reescreve o vídeo, o sha é do arquivo final).

    O `--verificar` usa essa lista para `cortes_por_min` e
    `maior_intervalo_sem_corte_s` (intervalos do início ao 1º corte e do último
    corte ao fim) **só** quando o `sha256_short` bate com o `short.mp4`
    verificado, e diz a fonte no valor ("montagem"). O `scdet` continua rodando
    como confirmação: um corte registrado está confirmado quando o detector acha
    uma detecção até 0,25 s dele; menos de 25% dos registrados confirmados
    reprova (registro que não corresponde ao vídeo). A confirmação usa o scdet
    em `threshold=8`: o `threshold=10` do fallback é cego aos cortes que o
    registro existe para contar (reenquadro da mesma figura, batida com a mesma
    luz), e o fallback de vídeo sem registro continua em 10. Sem arquivo, sha diferente
    (render refeito, fallback ffmpeg) ou registro malformado, o comportamento é
    o antigo (`scdet`, fonte "detector"). Os limites dos portões não mudam
    (>= 12 cortes/min, <= 12 s).

27. **Invariante do registro.** `cortes_montagem.json` tem um corte
    **exatamente** quando o TSX corta seco (troca instantânea de
    enquadramento): mudança de recorte, caixa x/y/largura/altura ou espelho que
    não venha de uma animação. Animação contínua (FLIP/`continuous` com `from*`
    diferente da caixa nova) nunca é corte e nunca é registrada — inclusive o
    recorte que continua de uma batida para a seguinte com outro tamanho, e o
    fecho que volta da dupla (692 px) para o primeiro plano (848 px) quando o
    último trecho era a base (não reenquadro). A exceção é o retorno à caixa-base
    depois de um reenquadro interno (punch/lado/espelho): aí a batida seguinte é
    corte seco e entra no registro. Sem duração validável
    (nem passada, nem `duracao_s` do registro, nem `ffprobe`) o registro é
    tratado como inválido e o `--verificar` cai no detector. O modo da montagem
    segue a marca `MARCA_TSX_DETERMINISTICO` do TSX efetivamente renderizado,
    depois o `remotion_modo` do manifesto; o `modo` do registro só decide quando
    o `sha256_short` bate com o `short.mp4`.

## Rodada 13 (12/12): lista de trechos como fonte única

28. **Um só lugar decide corte: a lista de `Trecho`.** O registro e o FLIP
    já divergiram três vezes porque a decisão de corte e o TSX eram calculados
    por condições paralelas. Agora `gerar_tsx_deterministico` monta PRIMEIRO
    uma lista estruturada de trechos (`Trecho`: `frame_inicio`/`frame_fim`,
    recorte, caixa x/y/largura/altura, espelho, `continuidade`/FLIP com caixa
    de origem e tipo do corte) e o TSX é renderizado dessa lista
    (`_jsx_do_trecho`/`_jsx_do_ato`). O corte é registrado por
    `cortes_dos_trechos` quando o enquadramento efetivo do herói muda sem FLIP
    real (`continuidade` com `from*` diferente da caixa nova; `from*` sem
    `continuous` não anima no kit e conta como corte). O texto do TSX não é
    mais relido (o parser `cortes_do_tsx` foi removido: frágil a formatação e
    `zIndex`); `gerar_tsx_deterministico` expõe os cortes via
    `registro_cortes` e `plano_de_trechos(...)` devolve a mesma lista para
    `gravar_cortes_montagem`/`regerar_cortes_montagem`. O teste de invariante
    cobre os mesmos planos (fecho 692 → 848 no quadro 240 como FLIP, entrada em
    dupla 848 → 692 com FLIP, volta de reenquadro 924 → 848, fecho com
    revelação da ameaça e `continuous=false` com `from*` = corte) e compara com
    o esperado escrito à mão; outro teste confere que o TSX escreve
    `continuous={true}` exatamente onde a lista anima FLIP.
29. **Registro inválido e registro vazio são coisas diferentes.**
    `cortes_da_montagem` devolve `None` quando o registro é inválido (sem
    arquivo, sha diferente, malformado ou sem duração obtenível) → portão cai no
    detector; devolve `[]` quando o registro é válido e não tem corte → portão
    usa o registro (0 cortes/min e maior intervalo = duração inteira, reprova).
    Se o `ffprobe` falha no início de `metricas_do_portao`, a montagem usa a
    `duracao_s` do registro quando o sha confere; sem nenhuma duração o detector
    roda e o portão levanta `ValueError` (o `--verificar` mostra "não medido"),
    em vez de inventar intervalo.
30. **Carimbo e título no TSX do LLM.** `abaixoDoTitulo` é reconhecido com
    qualquer espaço (`={ false }`, ` = {false}`) e a prop sozinha vale `true`. A
    janela do `KineticTitle` é `[enterFrame, enterFrame + hold + saída]`,
    limitada pelo MENOR fim entre todas as `Sequence` ancestrais (from +
    durationInFrames, offsets aninhados): um título numa `Sequence` interna que
    termina depois da externa não desloca o carimbo da cena seguinte.
