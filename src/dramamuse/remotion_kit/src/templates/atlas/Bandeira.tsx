import React from "react";
import type { Bandeira as BandeiraCfg } from "./types";

type Props = {
  bandeira: BandeiraCfg;
  largura: number;
  altura: number;
};

/** Bandeira estilizada: 2-3 faixas de cor, sem imagem de bandeira real. */
export const Bandeira: React.FC<Props> = ({ bandeira, largura, altura }) => {
  const faixas = (bandeira.faixas ?? []).filter(Boolean);
  if (!faixas.length) return null;
  const vertical = bandeira.orientacao === "v";
  const passo = (vertical ? largura : altura) / faixas.length;

  return (
    <svg
      width={largura}
      height={altura}
      viewBox={`0 0 ${largura} ${altura}`}
      style={{ filter: "drop-shadow(0 10px 30px rgba(0,0,0,0.65))" }}
    >
      <rect width={largura} height={altura} fill={faixas[0]} />
      {faixas.map((cor, i) => (
        <rect
          key={`${cor}-${i}`}
          x={vertical ? i * passo : 0}
          y={vertical ? 0 : i * passo}
          width={vertical ? passo : largura}
          height={vertical ? altura : passo}
          fill={cor}
        />
      ))}
      {/* Haste simplificada e brilho da dobra: leitura de bandeira, nao de foto. */}
      <rect x={0} y={0} width={largura} height={altura} fill="url(#atlas-dobra)" opacity={0.35} />
      <defs>
        <linearGradient id="atlas-dobra" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0%" stopColor="#000000" stopOpacity={0.35} />
          <stop offset="32%" stopColor="#ffffff" stopOpacity={0.12} />
          <stop offset="64%" stopColor="#000000" stopOpacity={0.16} />
          <stop offset="100%" stopColor="#000000" stopOpacity={0.4} />
        </linearGradient>
      </defs>
      <rect
        x={1}
        y={1}
        width={largura - 2}
        height={altura - 2}
        fill="none"
        stroke="#f6e6c8"
        strokeOpacity={0.5}
        strokeWidth={4}
      />
    </svg>
  );
};
