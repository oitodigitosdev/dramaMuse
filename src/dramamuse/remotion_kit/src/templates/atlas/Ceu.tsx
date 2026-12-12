import React from "react";
import { AbsoluteFill } from "remotion";
import type { TipoCena } from "./types";

const W = 1080;
const H = 1920;

/** Linha do chao: tudo abaixo disto e silhueta escura (nunca faixa clara). */
export const CHAO_Y = 1560;

type Paleta = { ceu: string[]; sol: string; brilho: string };

const PALETAS: Record<TipoCena, Paleta> = {
  abertura: { ceu: ["#2a0a14", "#7c2118", "#c9481c", "#ff9f43"], sol: "#ffd08a", brilho: "#ff7a2a" },
  sinal: { ceu: ["#200811", "#5c1714", "#a83617", "#f2863a"], sol: "#ffc477", brilho: "#ff6a1f" },
  lenda: { ceu: ["#1a0710", "#4f1413", "#93301a", "#e07a34"], sol: "#ffb96b", brilho: "#f05a1c" },
  ordem: { ceu: ["#100307", "#330b0e", "#631a13", "#b34b1c"], sol: "#ff9a55", brilho: "#c0330f" },
  fecho: { ceu: ["#080104", "#1e0508", "#3d0d0d", "#6b2411"], sol: "#ff8a44", brilho: "#8e2408" },
};

type Props = {
  tipo: TipoCena;
  progresso: number;
  semente: string;
};

/** Ceu em gradiente de por do sol + chao em silhueta escura em todo o rodape. */
export const Ceu: React.FC<Props> = ({ tipo, progresso, semente }) => {
  const paleta = PALETAS[tipo] ?? PALETAS.lenda;
  const id = `atlas-ceu-${tipo}`;
  const solY = 1330 + Math.sin(progresso * Math.PI) * 18;
  const solX = 540 + Math.sin(progresso * 1.7) * 40;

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
            <stop offset="45%" stopColor={paleta.brilho} stopOpacity={0.55} />
            <stop offset="100%" stopColor={paleta.brilho} stopOpacity={0} />
          </radialGradient>
        </defs>
        <rect width={W} height={H} fill={`url(#${id})`} />
        <circle cx={solX} cy={solY} r={520} fill={`url(#${id}-sol)`} />
        <circle cx={solX} cy={solY} r={118} fill={paleta.sol} opacity={0.92} />
        {/* Nuvens baixas em tiras, recortadas pelo contraluz. */}
        <g opacity={0.22} fill="#2a0a10">
          <ellipse cx={260} cy={1180} rx={330} ry={26} />
          <ellipse cx={820} cy={1080} rx={280} ry={20} />
          <ellipse cx={520} cy={1010} rx={220} ry={16} />
        </g>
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
        <g fill="#050204" opacity={0.95}>
          {Array.from({ length: 26 }, (_, i) => {
            const x = ((i * 137 + semente.length * 29) % W) + 8;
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
