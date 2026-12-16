import React from "react";
import { AbsoluteFill } from "remotion";
import type { TipoCena } from "./types";

const W = 1080;
const H = 1920;

/** Linha do chao: tudo abaixo disto e silhueta escura (nunca faixa clara). */
export const CHAO_Y = 1560;

export type Paleta = {
  ceu: string[];
  sol: string;
  brilho: string;
  /** Cores de relevo do mais distante ao mais proximo. */
  relevo: [string, string, string];
  vegetacao: string;
  neblina: string;
};

const PARADAS: { ato: number; paleta: Paleta }[] = [
  {
    ato: 0,
    paleta: {
      ceu: ["#2a0a14", "#7c2118", "#c9481c", "#ff9f43"],
      sol: "#ffd08a",
      brilho: "#ff7a2a",
      relevo: ["#5a1a20", "#3a0f18", "#1e0810"],
      vegetacao: "#16060c",
      neblina: "#ff9a54",
    },
  },
  {
    ato: 0.25,
    paleta: {
      ceu: ["#220914", "#5c1714", "#a83617", "#f2863a"],
      sol: "#ffc477",
      brilho: "#ff6a1f",
      relevo: ["#4a1420", "#300c16", "#18070e"],
      vegetacao: "#12050a",
      neblina: "#ff8a48",
    },
  },
  {
    ato: 0.5,
    paleta: {
      ceu: ["#1a0710", "#4f1413", "#93301a", "#e07a34"],
      sol: "#ffb96b",
      brilho: "#f05a1c",
      relevo: ["#3c1020", "#280a14", "#14060c"],
      vegetacao: "#0e0409",
      neblina: "#f07a3a",
    },
  },
  {
    ato: 0.75,
    paleta: {
      ceu: ["#14060f", "#3d0e18", "#74201c", "#b84c24"],
      sol: "#ff9f5c",
      brilho: "#c83a12",
      relevo: ["#2e0c1c", "#1e0712", "#10040a"],
      vegetacao: "#0b0308",
      neblina: "#d85a2c",
    },
  },
  {
    ato: 1,
    paleta: {
      ceu: ["#12040b", "#320c15", "#5c1a1a", "#a34424"],
      sol: "#ff934e",
      brilho: "#b8360e",
      relevo: ["#280a18", "#1a0610", "#0d0308"],
      vegetacao: "#090206",
      neblina: "#c44a22",
    },
  },
];

const hexParaRgb = (hex: string): [number, number, number] => {
  const limpo = hex.replace("#", "");
  const n = parseInt(limpo.length === 3 ? limpo.split("").map((c) => c + c).join("") : limpo, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
};

const misturar = (a: string, b: string, t: number): string => {
  const [r1, g1, b1] = hexParaRgb(a);
  const [r2, g2, b2] = hexParaRgb(b);
  const r = Math.round(r1 + (r2 - r1) * t);
  const g = Math.round(g1 + (g2 - g1) * t);
  const bl = Math.round(b1 + (b2 - b1) * t);
  return `#${((1 << 24) | (r << 16) | (g << 8) | bl).toString(16).slice(1)}`;
};

const paletaDaParada = (p: Paleta): Paleta => ({
  ceu: [...p.ceu],
  sol: p.sol,
  brilho: p.brilho,
  relevo: [...p.relevo] as [string, string, string],
  vegetacao: p.vegetacao,
  neblina: p.neblina,
});

/** Paleta muda ao longo dos atos da narrativa (0 = abertura, 1 = fecho). */
export const paletaDoAto = (ato: number): Paleta => {
  const t = Math.min(1, Math.max(0, Number.isFinite(ato) ? ato : 0));
  const primeira = PARADAS[0];
  const ultima = PARADAS[PARADAS.length - 1];
  if (t <= primeira.ato) return paletaDaParada(primeira.paleta);
  if (t >= ultima.ato) return paletaDaParada(ultima.paleta);
  for (let i = 0; i < PARADAS.length - 1; i++) {
    const a = PARADAS[i];
    const b = PARADAS[i + 1];
    if (t >= a.ato && t <= b.ato) {
      const k = (t - a.ato) / (b.ato - a.ato);
      return {
        ceu: a.paleta.ceu.map((cor, j) => misturar(cor, b.paleta.ceu[j], k)),
        sol: misturar(a.paleta.sol, b.paleta.sol, k),
        brilho: misturar(a.paleta.brilho, b.paleta.brilho, k),
        relevo: [
          misturar(a.paleta.relevo[0], b.paleta.relevo[0], k),
          misturar(a.paleta.relevo[1], b.paleta.relevo[1], k),
          misturar(a.paleta.relevo[2], b.paleta.relevo[2], k),
        ] as [string, string, string],
        vegetacao: misturar(a.paleta.vegetacao, b.paleta.vegetacao, k),
        neblina: misturar(a.paleta.neblina, b.paleta.neblina, k),
      };
    }
  }
  return paletaDaParada(ultima.paleta);
};

/** Mantida para leitura direta por tipo (compatibilidade interna). */
const ATO_POR_TIPO: Record<TipoCena, number> = {
  abertura: 0,
  sinal: 0.25,
  lenda: 0.5,
  ordem: 0.75,
  fecho: 1,
};

type Props = {
  tipo: TipoCena;
  progresso: number;
  semente: string;
  /** Progresso global da narrativa (0..1); sobrescreve o ato do tipo. */
  ato?: number;
  /** Identificador unico da cena (evita colisao de gradientes no crossfade). */
  uid?: string;
};

/** Ceu em gradiente de por do sol + chao em silhueta escura em todo o rodape. */
export const Ceu: React.FC<Props> = ({ tipo, progresso, semente, ato, uid }) => {
  const paleta = paletaDoAto(ato ?? ATO_POR_TIPO[tipo] ?? 0.5);
  const id = `atlas-ceu-${uid ?? tipo}`;
  const solY = 1310 + Math.sin(progresso * Math.PI) * 20;
  const solX = 540 + Math.sin(progresso * 1.7) * 46;
  const sementeNum = Array.from(semente).reduce((acc, c) => (acc * 31 + c.charCodeAt(0)) >>> 0, 7);

  return (
    <AbsoluteFill>
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} style={{ position: "absolute", inset: 0 }}>
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={paleta.ceu[0]} />
            <stop offset="38%" stopColor={paleta.ceu[1]} />
            <stop offset="64%" stopColor={paleta.ceu[2]} />
            <stop offset="82%" stopColor={paleta.ceu[3]} />
            <stop offset="100%" stopColor={paleta.ceu[3]} />
          </linearGradient>
          <radialGradient id={`${id}-sol`} cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor={paleta.sol} stopOpacity={0.95} />
            <stop offset="45%" stopColor={paleta.brilho} stopOpacity={0.5} />
            <stop offset="100%" stopColor={paleta.brilho} stopOpacity={0} />
          </radialGradient>
        </defs>
        <rect width={W} height={H} fill={`url(#${id})`} />
        <circle cx={solX} cy={solY} r={540} fill={`url(#${id}-sol)`} />
        <circle cx={solX} cy={solY} r={112} fill={paleta.sol} opacity={0.92} />
        {/* Nuvens finas e quentes: tracos leves, nunca uma nuvem preta gigante. */}
        <g opacity={0.2} fill={paleta.ceu[3]}>
          <path d="M -40 1140 C 160 1118 330 1126 470 1142 C 320 1152 150 1156 -40 1152 Z" />
          <path d="M 610 1048 C 760 1032 900 1038 1120 1054 C 930 1064 770 1066 610 1058 Z" />
          <path d="M 250 996 C 360 984 470 988 590 1000 C 470 1008 360 1008 250 1004 Z" />
        </g>
        {/* Brilho rasante no horizonte, preservado inclusive no fecho. */}
        <ellipse cx={solX} cy={CHAO_Y - 40} rx={720} ry={120} fill={paleta.brilho} opacity={0.14} />
        {/* Chao: silhueta escura cobrindo o rodape inteiro. */}
        <path
          d={`M 0 ${CHAO_Y + 18} C 170 ${CHAO_Y - 16} 330 ${CHAO_Y + 26} 520 ${CHAO_Y + 4}
              C 700 ${CHAO_Y - 18} 880 ${CHAO_Y + 30} ${W} ${CHAO_Y - 6} L ${W} ${H} L 0 ${H} Z`}
          fill="#0a0508"
        />
        <path
          d={`M 0 ${CHAO_Y + 120} C 220 ${CHAO_Y + 88} 440 ${CHAO_Y + 158} 700 ${CHAO_Y + 120}
              C 860 ${CHAO_Y + 96} 980 ${CHAO_Y + 140} ${W} ${CHAO_Y + 110} L ${W} ${H} L 0 ${H} Z`}
          fill="#050204"
        />
        {/* Tufos de mato no contraluz (mesma familia preta do chao). */}
        <g fill={paleta.vegetacao} opacity={0.95}>
          {Array.from({ length: 26 }, (_, i) => {
            const x = ((i * 137 + sementeNum % 997) % W) + 8;
            const h = 40 + ((i * 53) % 90);
            return (
              <path
                key={i}
                d={`M ${x} ${CHAO_Y + 40} q 6 ${-h * 0.6} ${14 + (i % 5)} ${-h} q 2 ${h * 0.6} ${8} ${h} z`}
              />
            );
          })}
        </g>
      </svg>
    </AbsoluteFill>
  );
};
