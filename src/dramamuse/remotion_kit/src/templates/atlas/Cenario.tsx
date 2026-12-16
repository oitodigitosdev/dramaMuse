import React, { useMemo } from "react";
import { AbsoluteFill } from "remotion";
import { CHAO_Y, type Paleta } from "./Ceu";

const W = 1080;
const H = 1920;

const hash = (texto: string): number =>
  Array.from(texto).reduce((acc, c) => (Math.imul(acc, 31) + c.charCodeAt(0)) >>> 0, 7);

type Props = {
  paleta: Paleta;
  progresso: number;
  semente: string;
};

type Arvore = { x: number; tronco: number; copa: number; lado: number };

/**
 * Cenario em camadas: relevo distante, colinas, linha de vegetacao e folhagem
 * em primeiro plano. Cada camada desliza em parallax e deixa o centro do ceu
 * livre (espaco negativo) para a leitura do texto e das silhuetas.
 */
export const Cenario: React.FC<Props> = ({ paleta, progresso, semente }) => {
  const p = Math.min(1, Math.max(0, progresso));
  const h = hash(semente);

  const arvores = useMemo<Arvore[]>(() => {
    const lista: Arvore[] = [];
    // Vegetacao nas laterais: o centro fica limpo.
    const posicoes = [40, 150, 248, 344, 742, 846, 946, 1042];
    posicoes.forEach((base, i) => {
      const jitter = ((h >> (i % 16)) & 31) - 15;
      lista.push({
        x: base + jitter,
        tronco: 22 + ((i * 7 + h) % 14),
        copa: 70 + ((i * 29 + (h >> 3)) % 58),
        lado: i % 2 === 0 ? 1 : -1,
      });
    });
    return lista;
  }, [h]);

  const drift = (fator: number) => (p - 0.5) * fator;

  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} style={{ position: "absolute", inset: 0 }}>
        {/* Relevo distante: serras suaves logo acima do horizonte. */}
        <g transform={`translate(${drift(-22)} 0)`}>
          <path
            d={`M -80 ${CHAO_Y - 150} L 60 ${CHAO_Y - 300} L 190 ${CHAO_Y - 200}
                L 330 ${CHAO_Y - 360} L 500 ${CHAO_Y - 190} L 650 ${CHAO_Y - 280}
                L 800 ${CHAO_Y - 170} L 960 ${CHAO_Y - 330} L 1160 ${CHAO_Y - 160}
                L 1160 ${CHAO_Y + 40} L -80 ${CHAO_Y + 40} Z`}
            fill={paleta.relevo[0]}
            opacity={0.92}
          />
        </g>
        {/* Colinas intermedias. */}
        <g transform={`translate(${drift(-44)} 0)`}>
          <path
            d={`M -60 ${CHAO_Y - 40} C 120 ${CHAO_Y - 170} 300 ${CHAO_Y - 90} 460 ${CHAO_Y - 120}
                C 620 ${CHAO_Y - 150} 760 ${CHAO_Y - 60} 900 ${CHAO_Y - 110}
                C 1000 ${CHAO_Y - 146} 1100 ${CHAO_Y - 90} 1140 ${CHAO_Y - 50}
                L 1140 ${CHAO_Y + 40} L -60 ${CHAO_Y + 40} Z`}
            fill={paleta.relevo[1]}
          />
        </g>
        {/* Neblina quente entre relevo e vegetacao, da profundidade. */}
        <rect
          x={0}
          y={CHAO_Y - 260}
          width={W}
          height={280}
          fill={paleta.neblina}
          opacity={0.1}
        />
        {/* Linha de vegetacao: arvores recortadas contra o contraluz. */}
        <g transform={`translate(${drift(-68)} 0)`} fill={paleta.relevo[2]}>
          {arvores.map((a, i) => {
            const base = CHAO_Y - 18 + ((i % 3) - 1) * 10;
            return (
              <g key={i}>
                <path
                  d={`M ${a.x - a.tronco / 2} ${base} L ${a.x - a.tronco / 3} ${base - 190}
                      L ${a.x + a.tronco / 3} ${base - 190} L ${a.x + a.tronco / 2} ${base} Z`}
                />
                <ellipse cx={a.x + a.lado * 12} cy={base - 230} rx={a.copa} ry={a.copa * 0.55} />
                <ellipse cx={a.x - a.lado * 26} cy={base - 196} rx={a.copa * 0.72} ry={a.copa * 0.4} />
              </g>
            );
          })}
        </g>
        {/* Folhagem em primeiro plano nos cantos, com brilho rasante do sol. */}
        <g transform={`translate(${drift(90)} 0)`}>
          <path
            d={`M -60 ${H + 20} L -60 ${H - 420} C 40 ${H - 360} 110 ${H - 260} 170 ${H - 120}
                C 90 ${H - 150} 40 ${H - 100} 0 ${H - 40} L 0 ${H + 20} Z`}
            fill={paleta.vegetacao}
          />
          <path
            d={`M ${W + 60} ${H + 20} L ${W + 60} ${H - 380} C ${W - 60} ${H - 330} ${W - 130} ${H - 220} ${W - 190} ${H - 90}
                C ${W - 100} ${H - 130} ${W - 40} ${H - 80} ${W} ${H - 30} L ${W} ${H + 20} Z`}
            fill={paleta.vegetacao}
          />
        </g>
      </svg>
    </AbsoluteFill>
  );
};
