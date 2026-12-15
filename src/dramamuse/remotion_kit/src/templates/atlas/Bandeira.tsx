import React from "react";
import type { Bandeira as BandeiraCfg } from "./types";

type Props = {
  pais: string;
  bandeira: BandeiraCfg;
  largura: number;
  altura: number;
};

/** Bandeira estilizada: 2-3 faixas de cor, sem imagem de bandeira real. */
export const Bandeira: React.FC<Props> = ({ pais, bandeira, largura, altura }) => {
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
      {/^(brazil|brasil)$/i.test(pais.trim()) && (
        <g>
          <rect width={largura} height={altura} fill="#009739" />
          <path d={`M${largura * 0.08} ${altura / 2} L${largura / 2} ${altura * 0.08} L${largura * 0.92} ${altura / 2} L${largura / 2} ${altura * 0.92}Z`} fill="#ffdf00" />
          <g transform={`translate(${largura / 2} ${altura / 2}) scale(${altura / 100})`}>
            <circle r="25" fill="#002776" />
            <path d="M-24 -7 Q0 -7 21 13" stroke="white" strokeWidth="3.5" fill="none" />
            {[[6,-12],[-17,1],[-9,8],[1,14],[3,5],[-3,6],[12,12]].map(([x,y]) => (
              <circle key={x} cx={x} cy={y} r="1.25" fill="white" />
            ))}
          </g>
        </g>
      )}
      {/^(the )?philippines$/i.test(pais.trim()) && (
        <g transform={`scale(${altura / 100})`} fill="#fcd116">
          <path d="M0 0 L86.6 50 L0 100Z" fill="white" />
          <circle cx="29" cy="50" r="10" />
          {Array.from({ length: 8 }, (_, i) => (
            <path key={i} transform={`rotate(${i * 45} 29 50)`} d="M26 39 L29 30 L32 39Z" />
          ))}
          {[[9, 15], [9, 85], [69, 50]].map(([x, y]) => (
            <path key={y} transform={`translate(${x} ${y})`} d="M0 -6 L1.4 -2 L6 -2 L2 1 L4 5 L0 3 L-4 5 L-2 1 L-6 -2 L-1.4 -2Z" />
          ))}
        </g>
      )}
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
