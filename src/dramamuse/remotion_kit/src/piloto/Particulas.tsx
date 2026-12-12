import React, { useMemo } from "react";
import { random, useCurrentFrame, useVideoConfig } from "remotion";
import type { TipoParticula } from "./types";

type ParticulasProps = {
  tipo: TipoParticula;
  semente: string;
  silhueta?: boolean;
};

const entre = (semente: string, i: number, min: number, max: number) =>
  min + random(`${semente}:${i}`) * (max - min);

const W = 1080;
const H = 1920;

export const Particulas: React.FC<ParticulasProps> = ({ tipo, semente, silhueta = false }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;

  const itens = useMemo(() => {
    if (tipo === "nenhuma") return [];
    const n =
      tipo === "vagalumes"
        ? 26
        : tipo === "poeira"
          ? 64
          : tipo === "chuva"
            ? 90
            : tipo === "folhas"
              ? 18
              : 5;
    return Array.from({ length: n }, (_, i) => ({
      i,
      x: entre(semente, i * 7 + 1, 0, W),
      y: entre(semente, i * 7 + 2, 0, H),
      tamanho: entre(semente, i * 7 + 3, 0.6, 1),
      vel: entre(semente, i * 7 + 4, 0.5, 1.5),
      fase: entre(semente, i * 7 + 5, 0, Math.PI * 2),
      extra: entre(semente, i * 7 + 6, 0, 1),
    }));
  }, [semente, tipo]);

  if (tipo === "nenhuma") return null;

  const base = silhueta ? "#ffb36b" : "#ffe9b0";

  return (
    <svg
      width={W}
      height={H}
      viewBox={`0 0 ${W} ${H}`}
      style={{ position: "absolute", inset: 0, pointerEvents: "none" }}
    >
      {tipo === "vagalumes" &&
        itens.map((p) => {
          const x = p.x + Math.sin(t * (0.5 + p.vel * 0.4) + p.fase) * 38;
          const y = p.y + Math.cos(t * (0.35 + p.vel * 0.3) + p.fase) * 26;
          const brilho = 0.35 + 0.65 * Math.abs(Math.sin(t * (0.9 + p.vel) + p.fase));
          return (
            <g key={p.i} opacity={brilho}>
              <circle cx={x} cy={y} r={14 * p.tamanho} fill={silhueta ? "#ff9a3c" : "#ffe28a"} opacity={0.18} />
              <circle cx={x} cy={y} r={3.4 * p.tamanho} fill={silhueta ? "#ffcf8a" : "#fff7c9"} />
            </g>
          );
        })}

      {tipo === "poeira" &&
        itens.map((p) => {
          const x = (p.x + t * 12 * p.vel) % (W + 40);
          const y = (p.y + Math.sin(t * 0.4 + p.fase) * 18 - t * 6 * p.vel + H) % H;
          return (
            <circle
              key={p.i}
              cx={x}
              cy={y}
              r={1.1 + p.tamanho * 2}
              fill={base}
              opacity={0.12 + p.extra * 0.28}
            />
          );
        })}

      {tipo === "chuva" &&
        itens.map((p) => {
          const y = (p.y + t * 1450 * p.vel) % (H + 160);
          const x = (p.x + t * 240 * p.vel) % (W + 120);
          const comp = 42 + p.extra * 54;
          return (
            <line
              key={p.i}
              x1={x}
              y1={y}
              x2={x - comp * 0.28}
              y2={y + comp}
              stroke={silhueta ? "#ffcf9a" : "#cfe0ef"}
              strokeWidth={1.4 + p.tamanho * 1.5}
              opacity={0.16 + p.extra * 0.32}
              strokeLinecap="round"
            />
          );
        })}

      {tipo === "neblina" &&
        itens.map((p) => {
          const x = p.x + Math.sin(t * 0.12 * p.vel + p.fase) * 160;
          const y = p.y * 0.8 + 220 + Math.cos(t * 0.09 + p.fase) * 40;
          return (
            <ellipse
              key={p.i}
              cx={x}
              cy={y}
              rx={380 + p.extra * 300}
              ry={130 + p.extra * 90}
              fill={silhueta ? "#ffb46b" : "#dbe4ea"}
              opacity={0.055 + p.extra * 0.045}
              style={{ filter: "blur(46px)" }}
            />
          );
        })}

      {tipo === "folhas" &&
        itens.map((p) => {
          const y = (p.y + t * 150 * p.vel) % (H + 80);
          const x = p.x + Math.sin(t * 0.8 + p.fase) * 80;
          const rot = (t * 70 * p.vel + p.fase * 40) % 360;
          return (
            <path
              key={p.i}
              d="M 0 -12 Q 12 -4 0 14 Q -12 -4 0 -12 Z"
              fill={silhueta ? "#ff9f4a" : "#8a6a3c"}
              opacity={0.35 + p.extra * 0.4}
              transform={`translate(${x} ${y}) rotate(${rot}) scale(${0.7 + p.tamanho})`}
            />
          );
        })}
    </svg>
  );
};
