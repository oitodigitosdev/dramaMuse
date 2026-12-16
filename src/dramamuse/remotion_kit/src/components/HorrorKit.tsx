import React, { useId, useLayoutEffect, useRef } from "react";
import {
  AbsoluteFill,
  Easing,
  Img,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export type Palette = "paper" | "noir" | "crimson";

// Tetos de camada: o carimbo fica sempre acima de qualquer recorte e abaixo do ImpactFlash.
// O card de documento fica acima dos recortes (a lingua nao cobre o texto) e
// abaixo do carimbo.
export const CUTOUT_Z_MAX = 20;
export const DOCUMENT_Z = 23;
export const EVIDENCE_TAG_Z = 24;
export const STAMP_Z = 25;
export const SOUND_BURST_Z = 26;
export const IMPACT_Z = 40;

// Faixa segura do palco: carimbo dentro de [64, 1080-64], recorte dentro de
// [24, 1080-24]. O numero e o palco de 1080x1920 (o kit so roda nele).
export const STAGE_WIDTH = 1080;
export const STAMP_MARGIN_X = 64;
export const CUTOUT_MARGIN_X = 24;
// Faixa propria do carimbo, logo abaixo do titulo. A faixa 250..360 nunca
// chega na cara de um recorte.
export const STAMP_BAND_TOP = 250;
export const STAMP_BAND_BOTTOM = 360;
// Zonas fixas da tela (regra 1): cabecalho 250..360, palco e legenda embaixo.
// Nada encosta na borda: 64 px de margem de seguranca em todas as faixas.
export const SAFE_MARGIN = 64;
export const HEADER_BAND_TOP = 250;
export const HEADER_BAND_BOTTOM = 360;
// Sublinhado do titulo: fica ABAIXO da faixa do cabecalho (marginTop + SVG de
// 22 px). A caixa real do titulo, portanto, termina em
// HEADER_BAND_BOTTOM + TITLE_UNDERLINE_GAP + TITLE_UNDERLINE_HEIGHT (388 px),
// nao em 360. Quem empilha algo sob o titulo usa estas constantes.
const TITLE_UNDERLINE_GAP = 6;
const TITLE_UNDERLINE_HEIGHT = 22;
// Altura que o sublinhado soma abaixo da faixa do cabecalho.
const TITLE_BOX_EXTRA = TITLE_UNDERLINE_GAP + TITLE_UNDERLINE_HEIGHT;
// Quando titulo e carimbo aparecem na mesma cena, o carimbo desce e empilha
// abaixo da caixa real do titulo (com sublinhado) com um respiro, em vez de
// disputar 250..360.
export const STAMP_STACK_GAP = 16;
export const STAMP_STACK_TOP = HEADER_BAND_BOTTOM + TITLE_BOX_EXTRA + STAMP_STACK_GAP;
// O palco comeca abaixo do cabecalho e termina acima da faixa da legenda
// (SyncedCaptions fica em bottom:245; a caixa tem ~90 px de altura).
export const CAPTION_BAND_TOP = 1570;
export const STAGE_TOP = HEADER_BAND_BOTTOM + SAFE_MARGIN; // 424
export const STAGE_BOTTOM = CAPTION_BAND_TOP - SAFE_MARGIN; // 1506
export const STAGE_HEIGHT = STAGE_BOTTOM - STAGE_TOP; // 1082
// Regra 9: o recorte principal ocupa de 55 a 70% da altura do palco.
export const HERO_HEIGHT_MIN = 0.55;
export const HERO_HEIGHT_MAX = 0.7;
// Regra 11: camera global 1.00 -> 1.04 por ato; o fundo anda menos (1.00 -> 1.02).
export const CAMERA_ZOOM_MAX = 1.04;
export const BG_ZOOM_MAX = 1.02;
// Rodada 4: o fundo tem de cobrir 100% do quadro. O blur do fundo espalha o
// desfoque ~3 sigma para fora do elemento; com o fundo colado no quadro, o
// fringe transparente aparecia como moldura cinza de ~20-30 px. O fundo e
// desenhado num retangulo maior que o quadro (margem abaixo), entao o fringe
// cai fora da area visivel mesmo com o blur no maximo e a camera em 1.00.
const BG_BLUR_PX = 3;
const BG_MARGEM_PX = Math.ceil(BG_BLUR_PX * 3) + 10; // 19 px
// Regra 13: titulo de uma linha preenche de 60 a 80% da largura util.
export const TITLE_TARGET_WIDTH = 0.72;
export const TITLE_MIN_FONT = 44;
// Toda cue de legenda fica 100% opaca a partir do quadro de inicio + 3.
export const CAPTION_FADE_FRAMES = 3;
// Rodada 4: a caixa do destaque chega na palavra nova em no maximo 3 quadros
// (interpolacao com easing out) e fica parada o resto da palavra. O spring
// antigo levava ~15 quadros e deixava a caixa entre duas palavras nos stills.
const CAPTION_SLIDE_FRAMES = 3;
// Titulo/cabecalho: entra por spring, fica ~1,5 s e sai (regra 2). A saida e
// mais rapida que a entrada e nenhum cabecalho sobrevive ao gancho (>2,5 s).
export const TITLE_HOLD_FRAMES = 45;
export const TITLE_GANCHO_HOLD_FRAMES = 75;
// Rodada 5: entrada e saida em 6 quadros cada (no maximo 12 quadros
// parcialmente visiveis no total). A saida e por mascara, com opacidade 1:
// o titulo nunca fica cinza/meio transparente na virada.
export const TITLE_EXIT_FRAMES = 6;
export const TITLE_ENTRY_FRAMES = 6;
// Flash: opacidade maxima 0,6 fora do corte para preto (regra 6).
export const FLASH_MAX_OPACITY = 0.6;
export const FLASH_FRAMES = 3;

// Estimativa de largura de texto: 0,74 do fontSize por caractere + espaco entre
// letras (10% do fontSize, o mesmo do ChalkStamp). Serve para reduzir a fonte
// antes do navegador cortar a palavra na borda (caixa alta mede mais que o
// antigo 0,62; "UNSOLICITED" perdia o "D" final).
const LARGURA_POR_CARACTERE = 0.74;
const ESPACO_LETRA_RELATIVO = 0.1;
const FONTE_MINIMA_CARIMBO = 40;
const FONTE_MAXIMA_CARIMBO = 104;

// Avanco real da BebasNeue-Regular (unidades/1000, medido no TTF oficial do
// kit). O titulo usa caixa alta (textTransform), entao a tabela cobre A-Z,
// digitos e pontuacao. O antigo 0,62 por caractere superestimava a fonte e
// deixava "THE WASHERWOMAN" em ~46% da largura util em vez de 60-80%.
const LETRA_BEBAS: Record<string, number> = {
  A: 0.401, B: 0.404, C: 0.383, D: 0.406, E: 0.363, F: 0.344,
  G: 0.391, H: 0.420, I: 0.192, J: 0.265, K: 0.414, L: 0.344,
  M: 0.538, N: 0.427, O: 0.400, P: 0.386, Q: 0.400, R: 0.403,
  S: 0.372, T: 0.364, U: 0.402, V: 0.382, W: 0.557, X: 0.406,
  Y: 0.394, Z: 0.362,
  "0": 0.400, "1": 0.400, "2": 0.400, "3": 0.400, "4": 0.400,
  "5": 0.400, "6": 0.400, "7": 0.400, "8": 0.400, "9": 0.400,
  " ": 0.160, ".": 0.188, ",": 0.188, ":": 0.188, ";": 0.188,
  "!": 0.210, "?": 0.363, "-": 0.270, "—": 0.500, "'": 0.160,
};
const ESPACO_TITULO_PX = 6;
const LARGURA_FALLBACK_BEBAS = 0.400;

/** Soma dos avancos da BebasNeue (em unidades de 1/1000 da fonte). */
function unidadesBebas(texto: string): number {
  let total = 0;
  for (const caractere of texto.toUpperCase()) {
    total += LETRA_BEBAS[caractere] ?? (
      caractere === " " ? LETRA_BEBAS[" "] : LARGURA_FALLBACK_BEBAS
    );
  }
  return total;
}

/** Largura real estimada do titulo na BebasNeue, com o espaco entre letras. */
function larguraTituloBebas(
  texto: string,
  fontSize: number,
  letterSpacing = ESPACO_TITULO_PX,
): number {
  const limpo = texto.trim();
  return unidadesBebas(limpo) * fontSize + Math.max(0, limpo.length - 1) * letterSpacing;
}

export const limitar = (valor: number, minimo: number, maximo: number): number =>
  Math.min(Math.max(valor, minimo), maximo);

export type FaixaDoCarimbo = {
  left: number;
  width: number;
  fontSize: number;
  lines: string[];
  letterSpacing: number;
};

/** Caixa do carimbo inteira dentro de [64, 1016] e texto reduzido para caber. */
export function faixaDoCarimbo(
  text: string,
  x: number | undefined,
  width: number,
): FaixaDoCarimbo {
  const larguraMaxima = STAGE_WIDTH - 2 * STAMP_MARGIN_X; // 952
  const caixa = limitar(width, 240, larguraMaxima);
  const centro = x === undefined
    ? STAGE_WIDTH / 2
    : limitar(x, STAMP_MARGIN_X + caixa / 2, STAGE_WIDTH - STAMP_MARGIN_X - caixa / 2);

  const limpo = text.trim().replace(/\s+/g, " ");
  const fator = LARGURA_POR_CARACTERE + ESPACO_LETRA_RELATIVO;
  const cabeNaLinha = (linha: string, fonte: number): boolean =>
    linha.length * fonte * fator <= caixa;

  let lines = [limpo];
  let fontSize = FONTE_MAXIMA_CARIMBO;

  if (limpo && !cabeNaLinha(limpo, fontSize)) {
    // Primeiro calcula a fonte que cabe em 1 linha (necessario para palavra
    // unica como "WAITING", "INVERTED", "SEVERED", "NIGHTFALL"), depois compara
    // com quebras em 2 linhas balanceadas e escolhe a maior fonte que cabe.
    let melhor: { lines: string[]; fontSize: number } = {
      lines: [limpo],
      fontSize: Math.floor(caixa / (limpo.length * fator)),
    };
    const palavras = limpo.split(" ");
    for (let corte = 1; corte < palavras.length; corte += 1) {
      const primeira = palavras.slice(0, corte).join(" ");
      const segunda = palavras.slice(corte).join(" ");
      const maior = Math.max(primeira.length, segunda.length);
      const fonte = Math.floor(caixa / (maior * fator));
      if (fonte > melhor.fontSize) {
        melhor = { lines: [primeira, segunda], fontSize: fonte };
      }
    }
    lines = melhor.lines;
    fontSize = melhor.fontSize;
  }

  fontSize = limitar(fontSize, FONTE_MINIMA_CARIMBO, FONTE_MAXIMA_CARIMBO);
  return {
    left: centro - caixa / 2,
    width: caixa,
    fontSize,
    lines,
    letterSpacing: Math.round(fontSize * ESPACO_LETRA_RELATIVO),
  };
}

/** Posicao final do recorte: a caixa inteira dentro de [24, 1056]. */
export function posicaoDoRecorte(
  x: number,
  width: number,
  height?: number,
  rotateDeg = 0,
  zoom = 1,
  limitarCaixa = true,
): { left: number; width: number } {
  const larguraMaxima = STAGE_WIDTH - 2 * CUTOUT_MARGIN_X; // 1032
  const caixa = limitar(width, 80, larguraMaxima);
  const altura = height && height > 0 ? height : caixa * 1.25;
  // A caixa que o espectador ve e a do retangulo rotacionado e ampliado pela
  // camera. Clampar so a largura crua deixava o canto esquerdo sair da margem
  // quando o recorte tinha 2-4 graus de inclinacao.
  const rad = (Math.abs(rotateDeg) * Math.PI) / 180;
  const bboxLargura = (caixa * Math.cos(rad) + altura * Math.sin(rad)) * zoom;
  const meia = bboxLargura / 2;
  // Rodada 7: o corte seco de reenquadramento (punch-in) pode sangrar para fora
  // da zona do palco; nesse caso o Python ja limitou a caixa ao quadro.
  const centro = limitarCaixa
    ? limitar(
        x,
        CUTOUT_MARGIN_X + meia,
        STAGE_WIDTH - CUTOUT_MARGIN_X - meia,
      )
    : x;
  return { left: centro, width: caixa };
}

/**
 * Posicao vertical final do recorte (regra 1): a caixa inteira — inclusive a
 * altura estimada/declarada — fica entre STAGE_TOP e STAGE_BOTTOM. Sem altura
 * conhecida o kit estima a proporcao mais alta comum dos recortes (1,25).
 */
export function posicaoVerticalDoRecorte(
  y: number,
  width: number,
  height?: number,
): { top: number; height: number } {
  const altura = height && height > 0 ? height : width * 1.25;
  const faixa = STAGE_BOTTOM - STAGE_TOP;
  if (altura >= faixa) {
    return { top: (STAGE_TOP + STAGE_BOTTOM) / 2, height: faixa };
  }
  const top = limitar(y, STAGE_TOP + altura / 2, STAGE_BOTTOM - altura / 2);
  return { top, height: altura };
}

export type FaixaDoTitulo = {
  lines: string[];
  fontSize: number;
  top: number;
};

/**
 * Titulo/cabecalho sempre dentro da faixa 250..360 (regra 1). Regra 13: uma
 * linha sempre que couber, com a fonte ajustada para preencher ~72% da largura
 * util (entre 60 e 80%). Duas linhas so quando a fonte de uma linha cairia
 * abaixo do minimo. Nunca vaza da tela (regra 4).
 */
export function faixaDoTitulo(
  title: string,
  size: number,
  y: number,
): FaixaDoTitulo {
  const largura = STAGE_WIDTH - 2 * SAFE_MARGIN; // 952
  const altura = HEADER_BAND_BOTTOM - HEADER_BAND_TOP; // 110
  const limpo = title.trim().replace(/\s+/g, " ");
  // Regra 13: a fonte cresce ate o texto medir ~72% da largura util. A medida
  // usa os avancos reais da BebasNeue (LETRA_BEBAS) + 6 px entre letras; o
  // fator generico antigo (0,62) deixava o titulo em ~46%.
  const larguraAlvo = largura * TITLE_TARGET_WIDTH;
  const fonteDaLargura = (linha: string): number => {
    const espacos = Math.max(0, linha.length - 1) * ESPACO_TITULO_PX;
    return Math.floor(
      (larguraAlvo - espacos) / Math.max(0.001, unidadesBebas(linha)),
    );
  };
  const cabeNaLinha = (linha: string, fonte: number): boolean =>
    larguraTituloBebas(linha, fonte) <= largura;

  const fonteMaxima = limitar(Math.round(size * 1.12), TITLE_MIN_FONT, 110);
  // Uma linha: a fonte que preenche a largura util alvo, limitada ao teto.
  const fonteUmaLinha = Math.min(fonteMaxima, fonteDaLargura(limpo));
  let lines = [limpo];
  let fontSize = fonteUmaLinha;
  if (limpo && !cabeNaLinha(limpo, fonteUmaLinha)) {
    // A palavra unica e mais larga que a faixa: reduz ate caber.
    fontSize = Math.max(
      1,
      Math.floor(largura / Math.max(0.001, unidadesBebas(limpo))),
    );
  }
  // Duas linhas so quando a fonte de uma linha fica abaixo do minimo.
  if (limpo && fontSize < TITLE_MIN_FONT) {
    const palavras = limpo.split(" ");
    let melhor: { lines: string[]; fontSize: number } = {
      lines: [limpo],
      fontSize,
    };
    for (let corte = 1; corte < palavras.length; corte += 1) {
      const primeira = palavras.slice(0, corte).join(" ");
      const segunda = palavras.slice(corte).join(" ");
      const fonte = Math.min(
        fonteDaLargura(primeira),
        fonteDaLargura(segunda),
      );
      if (
        fonte > melhor.fontSize
        && cabeNaLinha(primeira, fonte)
        && cabeNaLinha(segunda, fonte)
      ) {
        melhor = { lines: [primeira, segunda], fontSize: fonte };
      }
    }
    lines = melhor.lines;
    fontSize = melhor.fontSize;
  }
  // Uma linha em 0,92 de line-height precisa caber nos 110 px da faixa.
  const porAltura = Math.floor(altura / (0.92 * lines.length));
  fontSize = limitar(Math.min(fontSize, porAltura), 34, 110);
  const alturaTexto = fontSize * 0.92 * lines.length;
  return {
    lines,
    fontSize,
    top: limitar(y, HEADER_BAND_TOP, HEADER_BAND_BOTTOM - alturaTexto),
  };
}

/** Legenda dentro da faixa dela: reduz a fonte e quebra em no maximo 2 linhas. */
export function faixaDaLegenda(text: string): {
  lines: string[];
  fontSize: number;
} {
  const largura = STAGE_WIDTH - 2 * 72 - 52; // 884 px uteis dentro do box
  const limpo = text.trim().replace(/\s+/g, " ");
  const fator = 0.62;
  const cabeNaLinha = (linha: string, fonte: number): boolean =>
    linha.length * fonte * fator <= largura;

  let lines = [limpo];
  let fontSize = 48;
  if (limpo && !cabeNaLinha(limpo, fontSize)) {
    const palavras = limpo.split(" ");
    let melhor: { lines: string[]; fontSize: number } = {
      lines: [limpo],
      fontSize: Math.floor(largura / (limpo.length * fator)),
    };
    for (let corte = 1; corte < palavras.length; corte += 1) {
      const primeira = palavras.slice(0, corte).join(" ");
      const segunda = palavras.slice(corte).join(" ");
      const maior = Math.max(primeira.length, segunda.length);
      const fonte = Math.floor(largura / (maior * fator));
      if (fonte > melhor.fontSize) {
        melhor = { lines: [primeira, segunda], fontSize: fonte };
      }
    }
    lines = melhor.lines;
    fontSize = melhor.fontSize;
  }
  return { lines, fontSize: limitar(fontSize, 30, 48) };
}

export const Frame0Cover: React.FC<{ src: string }> = ({ src }) => {
  const frame = useCurrentFrame();
  if (frame !== 0) return null;
  return (
    <AbsoluteFill style={{ zIndex: 100, backgroundColor: "#000000" }}>
      <Img
        src={staticFile(src)}
        style={{ width: "100%", height: "100%", objectFit: "cover" }}
      />
    </AbsoluteFill>
  );
};

/**
 * Papel/gravura procedural para o ato `paper` sem fundo_id (regra 11/13). O
 * ato antes ficava um gradiente marrom chapado com aneis; aqui entram grao de
 * feTurbulence, hachura diagonal e manchas de papel, sem asset novo.
 */
const PaperGrain: React.FC<{ opacity?: number }> = ({ opacity = 1 }) => {
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  return (
    <svg
      width="1080"
      height="1920"
      viewBox="0 0 1080 1920"
      style={{ position: "absolute", inset: 0, pointerEvents: "none" }}
      aria-hidden
    >
      <defs>
        <filter id={`grao-${uid}`} x="0" y="0" width="100%" height="100%">
          <feTurbulence
            type="fractalNoise"
            baseFrequency="0.72"
            numOctaves="3"
            seed="11"
            stitchTiles="stitch"
          />
          <feColorMatrix type="saturate" values="0" />
          <feComponentTransfer>
            <feFuncA type="table" tableValues="0 1" />
          </feComponentTransfer>
        </filter>
        {/* Rodada 4: fibra longa em escala de papel (o grao fino sozinho nao
            aparecia em 1080x1920). */}
        <filter id={`fibra-${uid}`} x="0" y="0" width="100%" height="100%">
          <feTurbulence
            type="fractalNoise"
            baseFrequency="0.008 0.5"
            numOctaves="4"
            seed="7"
            stitchTiles="stitch"
          />
          <feColorMatrix type="saturate" values="0" />
          <feComponentTransfer>
            <feFuncA type="table" tableValues="0 0.55" />
          </feComponentTransfer>
        </filter>
        <filter id={`mancha-${uid}`} x="-20%" y="-20%" width="140%" height="140%">
          <feGaussianBlur stdDeviation="42" />
        </filter>
        <pattern
          id={`hachura-${uid}`}
          width="6"
          height="6"
          patternUnits="userSpaceOnUse"
          patternTransform="rotate(38)"
        >
          <line x1="0" y1="0" x2="0" y2="6" stroke="rgba(236,222,192,0.3)" strokeWidth="1.5" />
        </pattern>
      </defs>
      <rect
        width="1080"
        height="1920"
        filter={`url(#grao-${uid})`}
        opacity={Math.min(1, opacity)}
        style={{ mixBlendMode: "overlay" }}
      />
      <rect
        width="1080"
        height="1920"
        filter={`url(#fibra-${uid})`}
        opacity={0.62 * opacity}
        style={{ mixBlendMode: "multiply" }}
      />
      <rect width="1080" height="1920" fill={`url(#hachura-${uid})`} opacity={0.9} />
      <g filter={`url(#mancha-${uid})`} opacity={0.9 * opacity}>
        <ellipse cx="210" cy="520" rx="300" ry="420" fill="rgba(214,190,150,0.20)" />
        <ellipse cx="900" cy="1450" rx="340" ry="380" fill="rgba(198,172,132,0.16)" />
        <ellipse cx="560" cy="980" rx="420" ry="260" fill="rgba(70,52,34,0.18)" />
        <ellipse cx="120" cy="1640" rx="260" ry="220" fill="rgba(233,214,178,0.13)" />
        <ellipse cx="980" cy="180" rx="230" ry="200" fill="rgba(90,68,42,0.16)" />
      </g>
      {/* Marcas de tinta irregulares na borda: dao o envelhecimento sem virar
          moldura uniforme (a moldura de 90 px saiu na rodada 4). */}
      <g opacity={0.55 * opacity} fill="none" strokeLinecap="round">
        <path
          d="M0 120 Q 26 420 8 760 T 14 1180 Q 10 1420 0 1600"
          stroke="rgba(24,17,10,0.55)"
          strokeWidth="20"
        />
        <path
          d="M1080 260 Q 1058 560 1074 860 T 1066 1320 Q 1072 1580 1080 1740"
          stroke="rgba(24,17,10,0.5)"
          strokeWidth="16"
        />
        <path
          d="M60 0 Q 420 18 760 4 T 1020 0"
          stroke="rgba(20,14,8,0.45)"
          strokeWidth="14"
        />
        <path
          d="M120 1920 Q 480 1898 820 1914 T 1080 1906"
          stroke="rgba(20,14,8,0.5)"
          strokeWidth="18"
        />
      </g>
    </svg>
  );
};

export const Stage: React.FC<{
  palette?: Palette;
  bgImage?: string;
  bgOpacity?: number;
  rings?: boolean;
  shakeAtFrames?: number[];
  /** Cortes secos (relativos ao ato): a camera do fundo pula, sem flash. */
  bgCuts?: number[];
  children: React.ReactNode;
}> = ({
  palette = "noir",
  bgImage,
  bgOpacity = 1,
  rings = false,
  shakeAtFrames = [],
  bgCuts = [],
  children,
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();

  const bgColors: Record<Palette, string> = {
    paper: "#2A231B",
    noir: "#09090D",
    crimson: "#160507",
  };

  let shakeX = 0;
  let shakeY = 0;
  for (const sf of shakeAtFrames) {
    const dt = frame - sf;
    // Regra 11: o impacto da virada e amortecido em no maximo 6 quadros.
    if (dt >= 0 && dt <= 6) {
      const decay = 1 - dt / 6;
      shakeX += Math.sin(dt * 4.7) * 12 * decay;
      shakeY += Math.cos(dt * 5.3) * 9 * decay;
    }
  }

  // Regra 11: camera global lenta (1.00 -> 1.02 no fundo). Os recortes usam
  // 1.00 -> 1.04 (CAMERA_ZOOM_MAX), entao o fundo anda menos: paralaxe leve.
  const bgScale = interpolate(frame, [0, Math.max(1, durationInFrames)], [1.0, BG_ZOOM_MAX], {
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.quad),
  });
  // Corte de camera do fundo: alterna entre o enquadramento normal e um
  // punch-in deslocado. O fundo cobre o quadro nos dois estados.
  // Rodada 9: o salto de camera do fundo e forte (2,0x + pan) para o corte
  // aparecer no `scdet` mesmo com o heroi quase de ponta a ponta. Continua
  // sendo camera: nao ha flash nem escurecimento.
  const bgCutIdx = bgCuts.reduce((n, f) => n + (frame >= f ? 1 : 0), 0);
  const bgCutAtivo = bgCutIdx % 2 === 1;
  const bgCutScale = bgCutAtivo ? 2.6 : 1.0;
  const bgCutX = bgCutAtivo ? -260 : 0;
  const bgCutY = bgCutAtivo ? 170 : 0;
  const papel = palette === "paper";
  const papelProcedural = palette === "paper" && !bgImage;

  return (
    <AbsoluteFill
      style={{
        backgroundColor: bgColors[palette],
        overflow: "hidden",
        transform: `translate(${shakeX}px, ${shakeY}px)`,
        // Regra 4: no maximo duas familias — a condensada do cabecalho
        // (BebasNeueCustom) e a da legenda (MontserratExtraBoldCustom). A
        // serifada base do palco sai.
        fontFamily: "'MontserratExtraBoldCustom', 'Helvetica Neue', Arial, sans-serif",
      }}
    >
      <style>{`
        @font-face {
          font-family: 'BebasNeueCustom';
          src: url('${staticFile("fonts/BebasNeue-Regular.ttf")}') format('truetype');
          font-weight: 400;
          font-style: normal;
        }
        @font-face {
          font-family: 'MontserratExtraBoldCustom';
          src: url('${staticFile("fonts/Montserrat-ExtraBold.ttf")}') format('truetype');
          font-weight: 800;
          font-style: normal;
        }
      `}</style>
      {papelProcedural && (
        <>
          <AbsoluteFill
            style={{
              background:
                "radial-gradient(circle at 42% 34%, #4B3D2D 0%, #352C22 42%, #221C16 78%, #17120E 100%)",
            }}
          />
          <PaperGrain />
        </>
      )}

      {bgImage && (
        // Rodada 4: retangulo maior que o quadro; o fringe do blur cai fora.
        <div
          style={{
            position: "absolute",
            inset: `-${BG_MARGEM_PX}px`,
            overflow: "hidden",
          }}
        >
          <Img
            src={staticFile(bgImage)}
            style={{
              position: "absolute",
              inset: 0,
              width: "100%",
              height: "100%",
              objectFit: "cover",
              opacity: palette === "paper" ? Math.min(bgOpacity, 0.72) : bgOpacity,
              transform: `translate(${bgCutX}px, ${bgCutY}px) scale(${Math.max(1, bgScale) * bgCutScale})`,
              // Regra 11: fundo desfocado 2-4 px e escurecido atras do sujeito.
              // No ato paper o fundo reaproveitado vira papel: sepia, dessaturado,
              // escurecido, com o grao por cima (logo abaixo).
              filter:
                palette === "paper"
                  ? `blur(${BG_BLUR_PX}px) sepia(0.62) saturate(0.5) contrast(${bgCutAtivo ? 1.3 : 1.12}) brightness(${bgCutAtivo ? 0.7 : 0.56})`
                  : `blur(${BG_BLUR_PX}px) contrast(${bgCutAtivo ? 1.35 : 1.18}) brightness(${bgCutAtivo ? 1.6 : 1.35})`,
            }}
          />
        </div>
      )}

      {/* Grao de papel sempre no ato paper: cobre tambem o fundo reaproveitado. */}
      {papel && <PaperGrain opacity={papelProcedural ? 1 : 0.85} />}

      {rings && !papelProcedural && (
        <svg
          width="1080"
          height="1920"
          viewBox="0 0 1080 1920"
          style={{ position: "absolute", inset: 0, pointerEvents: "none" }}
        >
          {[190, 310, 440, 580].map((r, idx) => {
            const pulse = Math.sin(frame * 0.06 + idx * 0.9) * 10;
            return (
              <circle
                key={r}
                cx="540"
                cy="900"
                r={r + pulse}
                fill="none"
                stroke={palette === "paper" ? "rgba(216,195,160,0.10)" : "rgba(210,45,45,0.16)"}
                strokeWidth={idx === 0 ? 3 : 2}
                strokeDasharray={idx % 2 === 1 ? "12 10" : undefined}
              />
            );
          })}
        </svg>
      )}

      {/* Regra 11: luz de palco suave atras do sujeito, antes das camadas. */}
      <AbsoluteFill
        style={{
          pointerEvents: "none",
          background:
            "radial-gradient(circle at 50% 46%, rgba(255,226,190,0.32) 0%, rgba(255,226,190,0.21) 42%, rgba(255,226,190,0.07) 62%, transparent 78%)",
        }}
      />

      {children}

      <AbsoluteFill
        style={{
          pointerEvents: "none",
          background:
            palette === "paper"
              ? "radial-gradient(circle at 50% 45%, transparent 22%, rgba(12,9,6,0.72) 70%, rgba(12,9,6,0.86) 100%)"
              : "radial-gradient(circle at 50% 45%, transparent 32%, rgba(0,0,0,0.68) 70%, rgba(0,0,0,0.9) 100%)",
        }}
      />
    </AbsoluteFill>
  );
};

/**
 * Recorte heroi sobre o fundo do Stage. Rodada 11: o corte de ritmo e o punch
 * do proprio recorte (`alphaBox` fechado no rosto via `reframe`), sem close do
 * fundo em tela cheia. Entra ja na caixa nova, sem animacao.
 */
export const CutoutSticker: React.FC<{
  src: string;
  x: number;
  y: number;
  width: number;
  height?: number;
  enterFrame?: number;
  /**
   * Entrada animada do recorte. `"none"` desliga a animacao (o recorte entra
   * seco na caixa final); o gerador usa isso no corte de reenquadramento.
   */
  from?: "bottom" | "left" | "right" | "scale" | "none";
  rotateDeg?: number;
  floatAmp?: number;
  zIndex?: number;
  /** Regra 9: segundo plano da dupla — menor, mais alto, desfocado e escuro. */
  background?: boolean;
  blurPx?: number;
  darken?: number;
  /** Regra 10: continuidade entre batidas (FLIP de posicao e escala). */
  continuous?: boolean;
  fromX?: number;
  fromY?: number;
  fromWidth?: number;
  fromHeight?: number;
  /** Regra 11: camera global por ato e inicio relativo da batida no ato. */
  cameraFrames?: number;
  cameraStart?: number;
  /**
   * Rodada 7: corte seco de reenquadramento. A caixa ja vem fechada pelo
   * Python e pode sangrar a zona do palco (punch-in); o kit nao re-clampa.
   */
  reframe?: boolean;
  /**
   * Rodada 5: bbox do alfa em fracao do PNG (x0, y0, x1, y1). `width`/`height`
   * sao a caixa *visivel*; a imagem real e inflada por tras dela, entao a
   * borda transparente do PNG nao engole a escala do heroi.
   */
  alphaBox?: [number, number, number, number];
  espelhado?: boolean;
}> = ({
  src,
  x,
  y,
  width,
  height,
  enterFrame = 0,
  from = "bottom",
  rotateDeg = 0,
  floatAmp = 8,
  zIndex = 5,
  background = false,
  blurPx = 2.2,
  darken = 0.72,
  continuous = false,
  fromX,
  fromY,
  fromWidth,
  fromHeight,
  cameraFrames,
  cameraStart = 0,
  alphaBox,
  reframe = false,
  espelhado = false,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const [alfaX0, alfaY0, alfaX1, alfaY1] = alphaBox ?? [0, 0, 1, 1];
  const alfaW = Math.max(0.05, alfaX1 - alfaX0);
  const alfaH = Math.max(0.05, alfaY1 - alfaY0);
  const comAlfa =
    Boolean(alphaBox) && (alfaX0 > 0 || alfaY0 > 0 || alfaX1 < 1 || alfaY1 < 1);

  const localFrame = frame - enterFrame;
  if (localFrame < 0) return null;

  const progress = spring({
    frame: localFrame,
    fps,
    config: { damping: 14, stiffness: 130, mass: 0.85 },
  });

  let offsetX = 0;
  let offsetY = 0;
  let scale = 1;

  // Camera/ondulacao no tempo do ato, nao no tempo local da Sequence (que
  // zera a cada corte/batida e fazia o recorte pular no corte e no FLIP).
  const tempoCamera = cameraFrames && cameraFrames > 0
    ? cameraStart + frame
    : localFrame;
  const floatY = Math.sin(tempoCamera * 0.08) * floatAmp;
  const subtleRot = rotateDeg + Math.sin(tempoCamera * 0.045) * 1.4;
  // Regra 6: o recorte nunca nasce invisivel no primeiro quadro da batida
  // (o filtro do contact sheet cai justamente ali e lia "plano vazio").
  const opacity = 1;

  // Regra 1: a caixa inteira (largura E altura) fica na zona do palco. A
  // altura vem do manifesto quando o montador conhece o asset; sem ela o kit
  // estima 1,25x a largura. A inclinacao (inclusive o wobble) e o zoom da
  // camera entram na conta: o canto do retangulo rotacionado nunca cruza a
  // margem de 24 px.
  const caixa = posicaoDoRecorte(
    x, width, height, Math.abs(rotateDeg) + 1.6, CAMERA_ZOOM_MAX, !reframe,
  );
  const vertical = reframe
    ? {
        top: y,
        height: height && height > 0 ? height : caixa.width * 1.25,
      }
    : posicaoVerticalDoRecorte(y, caixa.width, height);
  const alturaBase = vertical.height && vertical.height > 0
    ? vertical.height
    : caixa.width * 1.25;
  const rad = ((Math.abs(rotateDeg) + 1.6) * Math.PI) / 180;
  const meiaLargura = (
    (caixa.width * Math.cos(rad) + alturaBase * Math.sin(rad)) * CAMERA_ZOOM_MAX
  ) / 2;
  const meiaAltura = (
    (caixa.width * Math.sin(rad) + alturaBase * Math.cos(rad)) * CAMERA_ZOOM_MAX
  ) / 2;
  // Folga real entre a caixa final e a borda. A entrada so anda o que cabe;
  // nunca comeca fora da tela (era o corte na esquerda do 1o plano).
  const folgaEsq = Math.max(0, caixa.left - meiaLargura - CUTOUT_MARGIN_X);
  const folgaDir = Math.max(
    0, STAGE_WIDTH - CUTOUT_MARGIN_X - (caixa.left + meiaLargura),
  );
  const folgaBaixo = Math.max(
    0, STAGE_BOTTOM - (vertical.top + meiaAltura),
  );

  if (!continuous) {
    if (from === "bottom") {
      offsetY = interpolate(progress, [0, 1], [Math.min(150, folgaBaixo), 0]);
    }
    if (from === "left") {
      offsetX = interpolate(progress, [0, 1], [-Math.min(180, folgaEsq), 0]);
    }
    if (from === "right") {
      offsetX = interpolate(progress, [0, 1], [Math.min(180, folgaDir), 0]);
    }
    if (from === "scale") scale = interpolate(progress, [0, 1], [0.88, 1]);
  }

  // Regra 10: FLIP curto — o recorte que continua comeca na caixa da batida
  // anterior e anima posicao e escala ate a caixa nova, sem corte.
  let left = caixa.left;
  let top = vertical.top;
  let larguraAtual = caixa.width;
  if (continuous && fromX !== undefined && fromWidth !== undefined) {
    // O FLIP tem de medir a caixa anterior com a MESMA regra da caixa de
    // destino (`reframe`/limitarCaixa). Antes, o reenquadro clampava a caixa
    // anterior e a animava por spring, virando deslize em vez de corte seco.
    const caixaAnterior = posicaoDoRecorte(
      fromX, fromWidth, fromHeight ?? height,
      Math.abs(rotateDeg) + 1.6, CAMERA_ZOOM_MAX, !reframe,
    );
    const verticalAnterior = reframe
      ? {
          top: fromY ?? y,
          height: fromHeight && fromHeight > 0
            ? fromHeight
            : caixaAnterior.width * 1.25,
        }
      : posicaoVerticalDoRecorte(
          fromY ?? y,
          caixaAnterior.width,
          fromHeight ?? height,
        );
    const flip = spring({
      frame: localFrame,
      fps,
      config: { damping: 22, stiffness: 210, mass: 0.6 },
    });
    left = interpolate(flip, [0, 1], [caixaAnterior.left, caixa.left]);
    top = interpolate(flip, [0, 1], [verticalAnterior.top, vertical.top]);
    larguraAtual = interpolate(flip, [0, 1], [caixaAnterior.width, caixa.width]);
  }

  // Regra 11: aproximacao lenta por ato (1.00 -> 1.04); o fundo usa 1.02.
  const zoom = cameraFrames && cameraFrames > 0
    ? interpolate(tempoCamera, [0, cameraFrames], [1, CAMERA_ZOOM_MAX], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
        easing: Easing.out(Easing.quad),
      })
    : 1;

  // Regra 11: luz de recorte vermelha sutil atras do heroi; o segundo plano
  // fica desfocado e escurecido. Regra 3: sombra de contato suave.
  const filtros = [
    background
      ? `blur(${blurPx}px) brightness(${darken})`
      : "drop-shadow(0 0 16px rgba(201,42,42,0.34))",
    "drop-shadow(0px 10px 18px rgba(0, 0, 0, 0.38))",
  ];

  // Rodada 5: `width`/`height` sao a caixa visivel (bbox do alfa). A imagem
  // real entra inflada por tras dela (padding transparente do PNG) e o FLIP
  // escala as duas coisas junto.
  const escalaCaixa = larguraAtual / Math.max(1, caixa.width);
  const larguraVisivel = larguraAtual;
  const alturaVisivel = alturaBase * escalaCaixa;
  const larguraImagem = larguraVisivel / alfaW;
  const alturaImagem = alturaVisivel / alfaH;

  return (
    <div
      style={{
        position: "absolute",
        left,
        top,
        width: larguraVisivel,
        height: comAlfa ? alturaVisivel : undefined,
        // Rodada 8: a imagem inflada atras do alphaBox so pode aparecer dentro
        // da caixa visivel. Sem o corte, o punch (alphaBox fechado no rosto)
        // mostrava a figura inteira ampliada por fora da caixa e invadia a
        // legenda.
        overflow: comAlfa ? "hidden" : undefined,
        zIndex: Math.min(zIndex, CUTOUT_Z_MAX),
        opacity,
        transform: `translate(-50%, -50%) translate(${offsetX}px, ${offsetY + floatY}px) scale(${scale * zoom}) rotate(${subtleRot}deg)`,
        filter: filtros.join(" "),
      }}
    >
      {comAlfa ? (
        <Img
          src={staticFile(src)}
          style={{
            position: "absolute",
            left: -(espelhado ? 1 - alfaX1 : alfaX0) * larguraImagem,
            top: -alfaY0 * alturaImagem,
            width: larguraImagem,
            height: alturaImagem,
            maxWidth: "none",
            display: "block",
            transform: espelhado ? "matrix(-1, 0, 0, 1, 0, 0)" : undefined,
          }}
        />
      ) : (
        <Img
          src={staticFile(src)}
          style={{
            width: "100%",
            height: "auto",
            display: "block",
            transform: espelhado ? "matrix(-1, 0, 0, 1, 0, 0)" : undefined,
          }}
        />
      )}
    </div>
  );
};

export const KineticTitle: React.FC<{
  /** Aceito por compatibilidade: o sobretitulo pequeno saiu de vez (regra 2). */
  kicker?: string;
  title: string;
  y?: number;
  enterFrame?: number;
  color?: string;
  accentColor?: string;
  size?: number;
  underline?: boolean;
  /** Quanto tempo o cabecalho fica na tela antes de sair (~1,5 s por padrao). */
  holdFrames?: number;
}> = ({
  kicker: _kicker,
  title,
  y = HEADER_BAND_TOP,
  enterFrame = 0,
  color = "#F2EAD8",
  accentColor = "#C92A2A",
  size = 110,
  underline = true,
  holdFrames = TITLE_HOLD_FRAMES,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const local = frame - enterFrame;
  // Regra 2: fora da janela de entrada/permanencia/saida o cabecalho fica
  // vazio. A saida (8 quadros) e mais rapida que a entrada por spring.
  const hold = Math.max(1, holdFrames);
  if (local < 0 || local > hold + TITLE_EXIT_FRAMES) return null;

  const p = interpolate(local, [0, TITLE_ENTRY_FRAMES], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  // Regra 13: entrada por mascara (revelacao de baixo para cima), nunca fade.
  // Rodada 5: a saida tambem e por mascara (fecha de cima para baixo) e a
  // opacidade fica 1 do inicio ao fim; o texto sai inteiro, sem ficar cinza.
  const alturaRevelada = hold === TITLE_GANCHO_HOLD_FRAMES ? 0 : (1 - p) * 100;
  const saida = interpolate(local, [hold, hold + TITLE_EXIT_FRAMES], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.in(Easing.cubic),
  });
  const alturaEscondida = saida * 100;
  const lineDraw = interpolate(local, [0, TITLE_ENTRY_FRAMES], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.quad),
  });

  const resolvedColor =
    color === "#141210" || color === "#181512" || color === "#000000" ? "#F2EAD8" : color;
  // Regra 1: a caixa inteira na faixa do cabecalho; a fonte reduz/2 linhas
  // antes de vazar da tela (regra 4).
  const faixa = faixaDoTitulo(title, size, y);
  const underlineWidth = Math.min(560, faixa.fontSize * 5);

  return (
    <div
      style={{
        position: "absolute",
        top: faixa.top,
        left: SAFE_MARGIN,
        right: SAFE_MARGIN,
        textAlign: "center",
        zIndex: 12,
        // Opacidade sempre 1: entra e sai por mascara, nunca por fade.
        opacity: 1,
        clipPath: `inset(${alturaEscondida}% 0 ${Math.max(0, alturaRevelada)}% 0)`,
      }}
    >
      <div
        style={{
          fontFamily: "'BebasNeueCustom', 'Arial Black', sans-serif",
          fontSize: faixa.fontSize,
          fontWeight: 400,
          lineHeight: 0.92,
          letterSpacing: 6,
          color: resolvedColor,
          textTransform: "uppercase",
          textShadow: "0 8px 28px rgba(0,0,0,0.85)",
          overflowWrap: "break-word",
        }}
      >
        {faixa.lines.map((linha, indice) => (
          <div key={indice}>{linha}</div>
        ))}
      </div>
      {underline && (
        <svg
          width={underlineWidth}
          height={TITLE_UNDERLINE_HEIGHT}
          viewBox={`0 0 ${underlineWidth} ${TITLE_UNDERLINE_HEIGHT}`}
          style={{ marginTop: TITLE_UNDERLINE_GAP, overflow: "visible" }}
        >
          <path
            d={`M 10 12 Q ${underlineWidth / 2} 4 ${underlineWidth - 10} 14`}
            fill="none"
            stroke={accentColor}
            strokeWidth="10"
            strokeLinecap="round"
            strokeDasharray={underlineWidth}
            strokeDashoffset={underlineWidth * lineDraw}
          />
        </svg>
      )}
    </div>
  );
};

/**
 * Textura de papel envelhecido usada nos cartoes (regra 5): grao + fibra
 * diagonal + um leve tom de mancha. Fica atras do conteudo e nao captura
 * ponteiro.
 */
const CardPaper: React.FC<{ opacity?: number }> = ({ opacity = 1 }) => {
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  return (
    <svg
      width="100%"
      height="100%"
      viewBox="0 0 600 400"
      preserveAspectRatio="none"
      style={{
        position: "absolute",
        inset: 0,
        zIndex: 0,
        pointerEvents: "none",
        opacity,
      }}
      aria-hidden
    >
      <defs>
        <filter id={`papel-${uid}`} x="0" y="0" width="100%" height="100%">
          <feTurbulence
            type="fractalNoise"
            baseFrequency="0.85"
            numOctaves="3"
            seed="5"
            stitchTiles="stitch"
          />
          <feColorMatrix type="saturate" values="0" />
          <feComponentTransfer>
            <feFuncA type="table" tableValues="0 0.5" />
          </feComponentTransfer>
        </filter>
        <pattern
          id={`fibra-${uid}`}
          width="6"
          height="6"
          patternUnits="userSpaceOnUse"
          patternTransform="rotate(24)"
        >
          <line x1="0" y1="0" x2="0" y2="6" stroke="rgba(92,70,44,0.08)" strokeWidth="0.8" />
        </pattern>
      </defs>
      <rect width="600" height="400" fill={`url(#fibra-${uid})`} />
      <rect
        width="600"
        height="400"
        filter={`url(#papel-${uid})`}
        opacity="0.34"
        style={{ mixBlendMode: "multiply" }}
      />
      <ellipse cx="470" cy="330" rx="170" ry="120" fill="rgba(120,86,44,0.10)" />
      <ellipse cx="90" cy="60" rx="140" ry="90" fill="rgba(120,86,44,0.07)" />
    </svg>
  );
};

export const DocumentCard: React.FC<{
  label: string;
  quote: string;
  sublabel?: string;
  x?: number;
  y?: number;
  width?: number;
  rotateDeg?: number;
  enterFrame?: number;
  dark?: boolean;
}> = ({
  label,
  quote,
  sublabel,
  x = 540,
  y = 1180,
  width = 760,
  rotateDeg,
  enterFrame = 0,
}) => {
  const frame = useCurrentFrame();
  const local = frame - enterFrame;
  if (local < 0) return null;

  // Entrada sem deslocamento: o card so ganha opacidade nos 6 primeiros quadros.
  // Deslizar o card (translateX) com opacidade parcial deixava dois textos
  // sobrepostos por ~18 quadros, lidos como texto fantasma/duplicado.
  const entrada = interpolate(local, [0, 6], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  // Rodada 4: sem label e sem quote o cartao de papel entrava vazio; nao entra.
  if (!label.trim() && !quote.trim()) return null;
  const caixa = posicaoDoRecorte(x, width);
  // Regra 1/5: o card inteiro fica no palco; altura estimada pelo texto.
  const linhasEstimadas = Math.max(1, Math.ceil(quote.length / 28));
  const alturaEstimada = 150 + linhasEstimadas * 50;
  const vertical = posicaoVerticalDoRecorte(y, caixa.width, alturaEstimada);
  const inclinacao = rotateDeg ?? (x < STAGE_WIDTH / 2 ? -1.8 : 1.6);

  return (
    <div
      style={{
        position: "absolute",
        left: caixa.left,
        top: vertical.top,
        width: caixa.width,
        boxSizing: "border-box",
        zIndex: DOCUMENT_Z,
        opacity: entrada,
        // Papel envelhecido, levemente torto e com sombra de contato (regra 5).
        transform: `translate(-50%, -50%) rotate(${inclinacao}deg)`,
        backgroundColor: "#E9DDC2",
        border: "1px solid rgba(33,25,18,0.42)",
        borderRadius: 2,
        padding: "24px 30px 26px",
        boxShadow:
          "0 22px 38px rgba(0,0,0,0.60), 0 4px 9px rgba(0,0,0,0.36), inset 0 0 46px rgba(104,76,38,0.18)",
        overflow: "hidden",
      }}
    >
      <CardPaper />
      <div style={{ position: "relative", zIndex: 1 }}>
        <span
          style={{
            display: "inline-block",
            fontFamily: "'MontserratExtraBoldCustom', 'Helvetica Neue', Arial, sans-serif",
            fontSize: 15,
            fontWeight: 800,
            letterSpacing: 4,
            color: "#A22222",
            textTransform: "uppercase",
            border: "2px solid rgba(162,34,34,0.82)",
            padding: "3px 9px",
            transform: "rotate(-2.2deg)",
            marginBottom: 10,
          }}
        >
          {label}
        </span>
        <div
          style={{
            fontFamily: "'BebasNeueCustom', 'Arial Black', sans-serif",
            fontWeight: 400,
            fontSize: 42,
            lineHeight: 1.06,
            letterSpacing: 1,
            color: "#1B1510",
            textTransform: "uppercase",
          }}
        >
          {quote}
        </div>
        {sublabel && (
          <div
            style={{
              marginTop: 12,
              fontFamily: "'MontserratExtraBoldCustom', 'Helvetica Neue', Arial, sans-serif",
              fontSize: 15,
              fontWeight: 800,
              letterSpacing: 3,
              color: "#5A4630",
              textTransform: "uppercase",
            }}
          >
            {sublabel}
          </div>
        )}
      </div>
    </div>
  );
};

export const EvidenceTag: React.FC<{
  text: string;
  x?: number;
  y?: number;
  enterFrame?: number;
  rotateDeg?: number;
  color?: string;
  maxWidth?: number;
}> = ({
  text,
  x = 540,
  y = 1180,
  enterFrame = 0,
  rotateDeg = -2.5,
  color = "#C92A2A",
  maxWidth = 560,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const local = frame - enterFrame;
  if (local < 0) return null;

  const entrada = spring({
    frame: local,
    fps,
    config: { damping: 11, stiffness: 190, mass: 0.7 },
  });
  const escala = interpolate(entrada, [0, 1], [1.6, 1]);
  const opacity = interpolate(local, [0, 4], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });

  // Selo de dossie: caixa inteira dentro de [24, 1056] e faixa vertical que
  // nunca invade o titulo (y < 250) nem a legenda (y > 1220).
  const largura = limitar(maxWidth, 240, STAGE_WIDTH - 2 * STAMP_MARGIN_X);
  const caixa = posicaoDoRecorte(x, largura);
  const topo = limitar(y, HEADER_BAND_BOTTOM, STAGE_BOTTOM);

  return (
    <div
      style={{
        position: "absolute",
        left: caixa.left,
        top: topo,
        maxWidth: caixa.width,
        boxSizing: "border-box",
        zIndex: EVIDENCE_TAG_Z,
        opacity,
        transform: `translate(-50%, -50%) scale(${escala}) rotate(${rotateDeg}deg)`,
        backgroundColor: "rgba(250,246,236,0.95)",
        border: "5px solid " + color,
        color,
        fontFamily: "'MontserratExtraBoldCustom', 'Helvetica Neue', Arial, sans-serif",
        fontSize: 30,
        fontWeight: 900,
        letterSpacing: 5,
        lineHeight: 1.1,
        textTransform: "uppercase",
        textAlign: "center",
        padding: "12px 22px",
        boxShadow: "0 12px 26px rgba(0,0,0,0.34)",
        pointerEvents: "none",
      }}
    >
      {text}
    </div>
  );
};

export const ChalkStamp: React.FC<{
  text: string;
  translation?: string;
  x?: number;
  y?: number;
  width?: number;
  enterFrame?: number;
  wipeFrame?: number;
  zIndex?: number;
  /** Empilha o carimbo abaixo da faixa do titulo quando os dois coexistrem. */
  abaixoDoTitulo?: boolean;
}> = ({
  text,
  translation,
  x,
  y = 330,
  width = 900,
  enterFrame = 0,
  wipeFrame,
  zIndex = STAMP_Z,
  abaixoDoTitulo = false,
}) => {
  const frame = useCurrentFrame();
  const local = frame - enterFrame;
  if (local < 0) return null;

  const opacity = interpolate(local, [0, 8], [0, 0.95], {
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  const wipeProgress =
    wipeFrame !== undefined
      ? interpolate(frame, [wipeFrame, wipeFrame + 18], [0, 1], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
          easing: Easing.in(Easing.cubic),
        })
      : 0;

  // Faixa propria logo abaixo do titulo: a caixa fica inteira dentro de
  // [64, 1016], a fonte encolhe para o texto caber.
  const faixa = faixaDoCarimbo(text, x, width);
  // Rodada 6: o clamp era só do topo, então o texto descia até ~430 px e
  // encostava na cabeça do recorte grande. Agora a caixa inteira fecha dentro
  // de 250..360: o topo recua pela altura do texto.
  const alturaTexto = faixa.fontSize * 0.98 * faixa.lines.length;
  // Com titulo na mesma cena, o carimbo empilha abaixo da faixa do cabecalho
  // (o titulo sempre termina em <= 360) para as caixas nunca se sobreporem.
  const topo = abaixoDoTitulo
    ? Math.max(STAMP_STACK_TOP, STAMP_BAND_BOTTOM)
    : limitar(
        y,
        STAMP_BAND_TOP,
        Math.max(STAMP_BAND_TOP, STAMP_BAND_BOTTOM - alturaTexto),
      );

  return (
    <div
      style={{
        position: "absolute",
        top: topo,
        left: faixa.left,
        width: faixa.width,
        textAlign: "center",
        zIndex: Math.max(zIndex, CUTOUT_Z_MAX + 1),
        opacity: opacity * (1 - wipeProgress * 0.72),
        filter: wipeProgress > 0 ? `blur(${wipeProgress * 7}px)` : "none",
      }}
    >
      <div
        style={{
          // Regra 4: a serifada gigante sai; o carimbo usa a condensada.
          fontFamily: "'BebasNeueCustom', 'Arial Black', sans-serif",
          fontSize: faixa.fontSize,
          fontWeight: 400,
          lineHeight: 0.98,
          letterSpacing: faixa.letterSpacing,
          color: "#F6F4EC",
          textShadow: "0 2px 10px rgba(0,0,0,0.65)",
          transform: "rotate(-3deg)",
          whiteSpace: "normal",
          overflowWrap: "break-word",
        }}
      >
        {faixa.lines.map((linha, indice) => (
          <div key={indice}>{linha}</div>
        ))}
      </div>
      {translation && (
        <div
          style={{
            marginTop: 8,
            fontFamily: "'MontserratExtraBoldCustom', 'Helvetica Neue', Arial, sans-serif",
            fontSize: 28,
            fontWeight: 800,
            letterSpacing: 5,
            color: "#C92A2A",
            textTransform: "uppercase",
          }}
        >
          {translation}
        </div>
      )}
    </div>
  );
};

export const SoundBurst: React.FC<{
  atFrames: number[];
  label?: string;
  x?: number;
  y?: number;
  color?: string;
}> = ({ atFrames, label, x, y, color = "#F5EFE0" }) => {
  const frame = useCurrentFrame();
  const cx = limitar(x ?? 540, 180, 900);
  const cy = limitar(y ?? 790, 380, 1180);
  const ativos = atFrames.filter((at) => frame >= at && frame <= at + 14);
  if (ativos.length === 0) return null;

  return (
    <svg
      width="1080"
      height="1920"
      viewBox="0 0 1080 1920"
      style={{ position: "absolute", inset: 0, zIndex: SOUND_BURST_Z, pointerEvents: "none" }}
    >
      {ativos.map((at, idx) => {
        const local = frame - at;
        const progress = limitar(local / 14, 0, 1);
        const escala = interpolate(local, [0, 14], [1, 1.24], { extrapolateRight: "clamp" });
        const opacity = interpolate(local, [0, 2, 14], [0, 1, 0], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        });
        return (
          <g key={`${at}-${idx}`} opacity={opacity}>
            {[0, 1, 2].map((indice) => (
              <circle
                key={indice}
                cx={cx}
                cy={cy}
                r={90 + indice * 78 + progress * 190}
                fill="none"
                stroke={color}
                strokeWidth={8 - indice * 2}
                strokeDasharray="34 22"
              />
            ))}
            {label && (
              <text
                x={cx}
                y={cy}
                textAnchor="middle"
                dominantBaseline="middle"
                fill={color}
                fontFamily="'BebasNeueCustom', 'Arial Black', sans-serif"
                fontSize={124}
                letterSpacing={8}
                transform={`rotate(-5 ${cx} ${cy}) translate(${cx} ${cy}) scale(${escala}) translate(${-cx} ${-cy})`}
              >
                {label}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
};

export type ExplainerGraphicType =
  | "relogio"
  | "contagem"
  | "linha_do_tempo"
  | "mapa"
  | "diagrama";

export const ExplainerGraphic: React.FC<{
  tipo: ExplainerGraphicType;
  rotulos?: string[];
  valor?: string | number | null;
  x?: number;
  y?: number;
  width?: number;
  enterFrame?: number;
  palette?: Palette;
  accentColor?: string;
  inkColor?: string;
}> = ({
  tipo,
  rotulos = [],
  valor = null,
  x = 540,
  y = 660,
  width = 800,
  enterFrame = 0,
  palette: _palette = "noir",
  accentColor = "#A22222",
  inkColor,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const local = frame - enterFrame;
  if (local < 0) return null;

  const resolvedWidth = Math.max(width, 320);
  // Regra 5: tinta escura sobre papel envelhecido, nao widget de interface.
  const ink = inkColor || "#1B1510";
  const progress = interpolate(local, [0, Math.max(18, fps)], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.inOut(Easing.quad),
  });
  const entrada = spring({ frame: local, fps, config: { damping: 18, stiffness: 120 } });
  const opacity = interpolate(local, [0, 6], [0, 1], {
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  const offsetY = interpolate(entrada, [0, 1], [40, 0], {
    easing: Easing.out(Easing.cubic),
  });

  const desenho = (total: number) => ({
    strokeDasharray: total,
    strokeDashoffset: total * (1 - progress),
  });

  const textoValor = valor === null || valor === undefined ? "" : String(valor);
  // Cartao sem conteudo nunca entra: evita a moldura de papel vazia.
  if (
    (tipo === "diagrama" || tipo === "linha_do_tempo") && rotulos.length === 0
  ) {
    return null;
  }
  if (tipo === "contagem" && rotulos.length === 0 && textoValor === "") {
    return null;
  }
  // A moldura so aparece depois que o conteudo ja esta visivel; sem isso o
  // primeiro quadro da batida mostrava um retangulo cinza sem texto/desenho.
  const prontidao = interpolate(local, [0, 8], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  const numeros = rotulos
    .map((r) => parseInt(r.replace(/[^0-9]/g, ""), 10))
    .filter((n) => Number.isFinite(n));
  const fonteCondensada = "'BebasNeueCustom', 'Arial Black', sans-serif";

  let conteudo: React.ReactNode = null;

  if (tipo === "relogio") {
    const match = textoValor.match(/(\d{1,2})(?:[:hH.](\d{1,2}))?/);
    const horas = match ? Math.min(12, Math.max(0, parseInt(match[1], 10))) : 12;
    const minutos = match && match[2] ? Math.min(59, parseInt(match[2], 10)) : 0;
    const giro = interpolate(local, [0, 26], [0, 1], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });
    const anguloHora = ((horas % 12) + minutos / 60) * 30 * giro;
    const anguloMinuto = minutos * 6 * giro;
    const rad = (graus: number) => ((graus - 90) * Math.PI) / 180;
    const circunferencia = 2 * Math.PI * 80;
    conteudo = (
      <svg width="100%" viewBox="0 0 200 200" style={{ overflow: "visible" }}>
        <circle cx={100} cy={100} r={80} fill="none" stroke={ink} strokeWidth={4} {...desenho(circunferencia)} />
        {Array.from({ length: 12 }).map((_, i) => {
          const a = (i * 30 - 90) * (Math.PI / 180);
          return (
            <line
              key={i}
              x1={100 + 66 * Math.cos(a)}
              y1={100 + 66 * Math.sin(a)}
              x2={100 + 76 * Math.cos(a)}
              y2={100 + 76 * Math.sin(a)}
              stroke={ink}
              strokeWidth={2.6}
              opacity={progress}
            />
          );
        })}
        <line
          x1={100}
          y1={100}
          x2={100 + 42 * Math.cos(rad(anguloHora))}
          y2={100 + 42 * Math.sin(rad(anguloHora))}
          stroke={ink}
          strokeWidth={7}
          strokeLinecap="round"
          opacity={progress}
        />
        <line
          x1={100}
          y1={100}
          x2={100 + 62 * Math.cos(rad(anguloMinuto))}
          y2={100 + 62 * Math.sin(rad(anguloMinuto))}
          stroke={accentColor}
          strokeWidth={4.5}
          strokeLinecap="round"
          opacity={progress}
        />
        <circle cx={100} cy={100} r={6} fill={accentColor} opacity={progress} />
        {textoValor && (
          <text x={100} y={178} textAnchor="middle" fill={ink} fontSize={26} fontFamily={fonteCondensada} letterSpacing={2}>
            {textoValor}
          </text>
        )}
      </svg>
    );
  } else if (tipo === "contagem") {
    const alvo = Number.isFinite(Number(valor)) && Number(valor) > 0
      ? Number(valor)
      : Math.max(1, ...numeros, rotulos.length || 3);
    const atual = Math.round(alvo * progress);
    conteudo = (
      <div style={{ textAlign: "center" }}>
        <div style={{ fontFamily: fonteCondensada, fontSize: 172, lineHeight: 0.9, color: ink, letterSpacing: 4 }}>
          {atual}
        </div>
        {rotulos.length > 0 && (
          <div style={{ marginTop: 6, fontFamily: fonteCondensada, fontSize: 30, letterSpacing: 3, textTransform: "uppercase", color: accentColor, transform: "rotate(-1.4deg)" }}>
            {rotulos[0]}
          </div>
        )}
      </div>
    );
  } else if (tipo === "linha_do_tempo") {
    const n = Math.max(1, rotulos.length);
    // Rodada 4: o `valor` (ex. NIGHT) nunca era desenhado e a batida ficava
    // com um cartao de papel quase vazio. Ele vira o titulo do grafico.
    const linhaBase = textoValor ? 100 : 70;
    const linhaTexto = textoValor ? 154 : 124;
    conteudo = (
      <svg width="100%" viewBox={`0 0 400 ${textoValor ? 230 : 190}`} style={{ overflow: "visible" }}>
        {textoValor && (
          <text
            x={200}
            y={46}
            textAnchor="middle"
            fill={accentColor}
            fontSize={52}
            fontFamily={fonteCondensada}
            letterSpacing={3}
          >
            {textoValor}
          </text>
        )}
        <line x1={30} y1={linhaBase} x2={370} y2={linhaBase} stroke={ink} strokeWidth={3.5} {...desenho(340)} />
        {rotulos.map((rotulo, i) => {
          const px = n === 1 ? 200 : 40 + (i * 320) / (n - 1);
          const entradaItem = interpolate(local, [i * 7, i * 7 + 14], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
          return (
            <g key={`${rotulo}-${i}`} opacity={entradaItem}>
              <circle cx={px} cy={linhaBase} r={9} fill={i === n - 1 ? accentColor : ink} />
              <text x={px} y={linhaTexto} textAnchor="middle" fill={ink} fontSize={24} fontFamily={fonteCondensada} letterSpacing={1.5}>
                {rotulo}
              </text>
            </g>
          );
        })}
      </svg>
    );
  } else if (tipo === "mapa") {
    // Bussola desenhada a traco de tinta (o cartao 56oN).
    const valorMapa = textoValor || rotulos[0] || "56°N";
    const circunferencia = 2 * Math.PI * 82;
    conteudo = (
      <div style={{ display: "flex", flexDirection: "column", alignItems: "center" }}>
        <svg width="100%" viewBox="0 0 220 228" style={{ overflow: "visible" }}>
          <circle cx={110} cy={106} r={82} fill="none" stroke={ink} strokeWidth={3} {...desenho(circunferencia)} />
          <circle cx={110} cy={106} r={68} fill="none" stroke="rgba(27,21,16,0.45)" strokeWidth={1.6} strokeDasharray="3 7" opacity={progress} />
          {Array.from({ length: 12 }).map((_, i) => {
            const a = (i * 30 - 90) * (Math.PI / 180);
            return (
              <line
                key={i}
                x1={110 + 74 * Math.cos(a)}
                y1={106 + 74 * Math.sin(a)}
                x2={110 + 82 * Math.cos(a)}
                y2={106 + 82 * Math.sin(a)}
                stroke={ink}
                strokeWidth={i % 3 === 0 ? 2.6 : 1.4}
                opacity={progress}
              />
            );
          })}
          <path
            d="M110 48 L124 120 L110 104 L96 120 Z"
            fill={accentColor}
            opacity={progress}
            transform="rotate(18 110 106)"
          />
          <path
            d="M 46 148 A 82 82 0 0 1 174 64"
            fill="none"
            stroke={accentColor}
            strokeWidth={2.4}
            strokeDasharray="5 7"
            opacity={progress * 0.9}
          />
          <circle cx={110} cy={106} r={5} fill={ink} />
          <text x={110} y={24} textAnchor="middle" fill={ink} fontSize={22} fontFamily={fonteCondensada} letterSpacing={2}>N</text>
          <text x={110} y={222} textAnchor="middle" fill={ink} fontSize={30} fontFamily={fonteCondensada} letterSpacing={2}>{valorMapa}</text>
        </svg>
      </div>
    );
  } else {
    // Diagrama desenhado: caixas de tinta ligadas por uma seta.
    const itens = rotulos.slice(0, 3);
    conteudo = (
      <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 2 }}>
        {itens.map((rotulo, i) => {
          const entradaItem = interpolate(local, [i * 8, i * 8 + 14], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
          return (
            <React.Fragment key={`${rotulo}-${i}`}>
              {i > 0 && (
                <svg width={36} height={30} viewBox="0 0 36 30" opacity={entradaItem}>
                  <path d="M18 2 L18 20" stroke={ink} strokeWidth={2.6} strokeLinecap="round" />
                  <path d="M11 18 L18 27 L25 18" fill="none" stroke={accentColor} strokeWidth={2.6} strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              )}
              <div
                style={{
                  border: "2px solid rgba(27,21,16,0.88)",
                  padding: "7px 16px",
                  fontFamily: fonteCondensada,
                  fontSize: 30,
                  letterSpacing: 2,
                  lineHeight: 1,
                  textTransform: "uppercase",
                  color: ink,
                  transform: `rotate(${i % 2 === 0 ? -0.9 : 0.8}deg)`,
                  opacity: entradaItem,
                }}
              >
                {rotulo}
              </div>
            </React.Fragment>
          );
        })}
      </div>
    );
  }

  // Rodada 4: cartao/grafico sem conteudo visivel nao entra. Era o caso da
  // batida de "Fog on the water.": o grafico de linha do tempo desenhava so a
  // linha e os rotulos, e o `valor` ficava de fora — um retangulo de papel
  // cinza ao lado da velha.
  const temConteudo =
    tipo === "relogio" || tipo === "contagem" || tipo === "mapa"
      ? true
      : tipo === "linha_do_tempo"
        ? Boolean(textoValor) || rotulos.some((r) => String(r).trim())
        : rotulos.some((r) => String(r).trim());
  if (!temConteudo) return null;

  const caixa = posicaoDoRecorte(x, resolvedWidth);
  // Regra 5: grafico inteiro dentro da zona do palco.
  const vertical = posicaoVerticalDoRecorte(y, caixa.width, caixa.width * 0.9);
  const inclinacao = x < STAGE_WIDTH / 2 ? 1.4 : -1.5;

  return (
    <div
      style={{
        position: "absolute",
        left: caixa.left,
        top: vertical.top,
        width: caixa.width,
        boxSizing: "border-box",
        transform: `translate(-50%, -50%) translateY(${offsetY}px) rotate(${inclinacao}deg)`,
        zIndex: 22,
        opacity: opacity * prontidao,
        backgroundColor: "#E9DDC2",
        border: "1px solid rgba(33,25,18,0.42)",
        borderRadius: 2,
        padding: "22px 26px",
        boxShadow:
          "0 22px 38px rgba(0, 0, 0, 0.62), 0 4px 9px rgba(0,0,0,0.36), inset 0 0 46px rgba(104,76,38,0.18)",
        overflow: "hidden",
        pointerEvents: "none",
      }}
    >
      <CardPaper />
      <div style={{ position: "relative", zIndex: 1 }}>{conteudo}</div>
    </div>
  );
};

export const ImpactFlash: React.FC<{
  atFrames: number[];
  color?: string;
  /** So os cortes para preto da virada acendem com cor cheia (regra 6). */
  fullColorFrames?: number[];
}> = ({ atFrames, color = "#000000", fullColorFrames = [] }) => {
  const frame = useCurrentFrame();
  const inicio = atFrames.find(
    (f) => frame >= f && frame < f + FLASH_FRAMES,
  );
  if (inicio === undefined) return null;
  // Rodada 5: o quadros da mesma batida de flash compartilham o mesmo tipo.
  // Antes so o primeiro quadro era cheio e os outros dois caíam para 0,6,
  // deixando o quadro inteiro cinza (titulo e legenda apagados). O corte para
  // preto vale para os 3 quadros (<= 4, regra 6); fora dele, 0,6 no maximo.
  const corteParaPreto = fullColorFrames.includes(inicio);
  return (
    <AbsoluteFill
      style={{
        backgroundColor: corteParaPreto ? "#000000" : color,
        opacity: corteParaPreto ? 1 : FLASH_MAX_OPACITY,
        zIndex: IMPACT_Z,
      }}
    />
  );
};

type CaptionWord = {
  text: string;
  startFrame: number;
  endFrame: number;
};

export type CaptionCue = {
  startFrame: number;
  endFrame: number;
  text: string;
  /** Tempos reais do provedor (ASS \k). Sem eles a legenda cai no proporcional. */
  words?: CaptionWord[];
};

export const SyncedCaptions: React.FC<{
  cues: CaptionCue[];
  darkThemeAtFrame?: (frame: number) => boolean;
  highlightWords?: string[];
}> = ({ cues, darkThemeAtFrame, highlightWords = [] }) => {
  const frame = useCurrentFrame();
  const caixaRef = useRef<HTMLDivElement | null>(null);
  const fundoRef = useRef<HTMLSpanElement | null>(null);
  void darkThemeAtFrame;
  void highlightWords;

  // Sobreposicao de cues: fica a cue mais recente que cobre o quadro (a antiga
  // nao volta a aparecer nem encolhe a nova).
  let ativa: CaptionCue | undefined;
  for (const cue of cues) {
    if (frame >= cue.startFrame && frame <= cue.endFrame) ativa = cue;
  }
  const escondida = frame === 0 || ativa === undefined;
  const active: CaptionCue = ativa ?? { startFrame: 0, endFrame: 0, text: "" };

  const palavras = active.text.split(/\s+/).filter(Boolean);
  const palavraBase = palavras.length > 0 ? palavras : [""];

  // Regra 7/14: quando o ASS traz o \k por palavra, o inicio de cada palavra e
  // o tempo real do provedor. So sem ele o destaque se distribui pelo tamanho
  // das palavras (fallback do SRT).
  const duracaoCue = Math.max(1, active.endFrame - active.startFrame);
  const pesos = palavraBase.map((w) => Math.max(1, w.length));
  const pesoTotal = pesos.reduce((soma, peso) => soma + peso, 0);
  const iniciosProporcionais: number[] = [];
  let acumulado = 0;
  for (let i = 0; i < palavraBase.length; i += 1) {
    iniciosProporcionais.push(acumulado);
    acumulado += (pesos[i] / pesoTotal) * duracaoCue;
  }
  const palavrasTempo = active.words && active.words.length === palavraBase.length
    ? active.words
    : null;
  const inicioDaPalavra = (indice: number): number => palavrasTempo
    ? palavrasTempo[indice].startFrame
    : active.startFrame + iniciosProporcionais[indice];

  let palavraAtiva = 0;
  for (let i = 0; i < palavraBase.length; i += 1) {
    if (frame >= inicioDaPalavra(i)) palavraAtiva = i;
  }

  // Causa da legenda apagada: o fade de entrada de 3 quadros era aplicado a
  // TODA cue, entao cues de 1-3 quadros nunca chegavam em 1. Cue curta nao tem
  // fade; cue longa fica 100% opaca a partir de inicio + 3.
  const local = frame - active.startFrame;
  const duracao = active.endFrame - active.startFrame;
  const op = duracao > CAPTION_FADE_FRAMES
    ? interpolate(local, [0, CAPTION_FADE_FRAMES], [0.9, 1], {
        extrapolateRight: "clamp",
        easing: Easing.out(Easing.cubic),
      })
    : 1;

  // Regra 4: a fonte reduz e o texto quebra em no maximo 2 linhas antes de
  // vazar da faixa da legenda. Os grupos ja chegam presos a frase (regra 7).
  const faixa = faixaDaLegenda(active.text);
  // Regra 14/rodada 4: uma unica caixa vermelha do tamanho da palavra atual
  // chega da caixa da palavra anterior em ATE 3 quadros (easing out) e fica
  // parada o resto do tempo dela. A medida vem do layout real das palavras
  // (inline-block); o useLayoutEffect aplica a caixa direto no DOM, porque o
  // Remotion fotografa o quadro antes de um setState.
  const quadrosNaPalavra = frame - inicioDaPalavra(palavraAtiva);
  const t = limitar(quadrosNaPalavra / CAPTION_SLIDE_FRAMES, 0, 1);
  const progresso = 1 - Math.pow(1 - t, 3); // easeOutCubic: 3 quadros e pronto
  const temAnterior = palavraAtiva > 0;

  useLayoutEffect(() => {
    const fundo = fundoRef.current;
    const base = caixaRef.current;
    if (!fundo || !base) return;
    const baseRect = base.getBoundingClientRect();
    // O player mede em pixels de tela, mas o destaque usa pixels da composição.
    if (!baseRect.width || !baseRect.height) return;
    const sx = base.offsetWidth / baseRect.width;
    const sy = base.offsetHeight / baseRect.height;
    const medir = (indice: number) => {
      const elemento = base.querySelector<HTMLElement>(`[data-palavra="${indice}"]`);
      if (!elemento) return null;
      const r = elemento.getBoundingClientRect();
      return {
        left: (r.left - baseRect.left) * sx,
        top: (r.top - baseRect.top) * sy,
        width: r.width * sx,
        height: r.height * sy,
      };
    };
    const atual = medir(palavraAtiva);
    const anterior = temAnterior ? medir(palavraAtiva - 1) : atual;
    if (!atual || !anterior) {
      fundo.style.opacity = "0";
      return;
    }
    const p = temAnterior ? progresso : 1;
    fundo.style.opacity = "1";
    fundo.style.left = `${anterior.left + (atual.left - anterior.left) * p}px`;
    fundo.style.top = `${anterior.top + (atual.top - anterior.top) * p}px`;
    fundo.style.width = `${anterior.width + (atual.width - anterior.width) * p}px`;
    fundo.style.height = `${anterior.height + (atual.height - anterior.height) * p}px`;
  });

  if (escondida) return null;

  let indicePalavra = 0;
  return (
    <div
      style={{
        position: "absolute",
        bottom: 245,
        left: 72,
        right: 72,
        textAlign: "center",
        zIndex: 30,
        opacity: op,
      }}
    >
      <div
        ref={caixaRef}
        style={{
          position: "relative",
          display: "inline-block",
          // Regra 14: sem pilula — so texto off-white com sombra suave e
          // contorno fino, sem caixa preta arredondada.
          padding: "8px 4px",
          fontFamily: "'MontserratExtraBoldCustom', 'Helvetica Neue', Arial, sans-serif",
          fontSize: faixa.fontSize,
          fontWeight: 800,
          lineHeight: 1.2,
          color: "#FAF6EE",
          textShadow: "0 2px 10px rgba(0,0,0,0.92), 0 1px 2px rgba(0,0,0,0.9)",
          WebkitTextStroke: "1px rgba(0,0,0,0.55)",
          paintOrder: "stroke fill",
          whiteSpace: "normal",
        }}
      >
        <span
          ref={fundoRef}
          style={{
            position: "absolute",
            left: 0,
            top: 0,
            width: 0,
            height: 0,
            opacity: 0,
            backgroundColor: "#B32626",
            borderRadius: 4,
            zIndex: 0,
            boxShadow: "0 2px 9px rgba(0,0,0,0.42)",
            pointerEvents: "none",
          }}
        />
        {faixa.lines.map((linha, indiceLinha) => (
          <div key={`linha-${indiceLinha}`} style={{ position: "relative", zIndex: 1 }}>
            {linha.split(/\s+/).filter(Boolean).map((w) => {
              const i = indicePalavra++;
              const atual = i === palavraAtiva;
              return (
                <span
                  key={`${w}-${i}`}
                  data-palavra={i}
                  style={{
                    position: "relative",
                    display: "inline-block",
                    color: atual ? "#FFFFFF" : "inherit",
                    padding: "2px 8px",
                    marginRight: 4,
                    zIndex: 1,
                  }}
                >
                  {w}
                </span>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
};
