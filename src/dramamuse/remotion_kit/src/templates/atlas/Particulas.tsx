import React, { useMemo } from "react";
import { random, useCurrentFrame, useVideoConfig } from "remotion";

const W = 1080;
const H = 1920;

const entre = (semente: string, i: number, min: number, max: number) =>
  min + random(`${semente}:${i}`) * (max - min);

type Props = { semente: string };

/** Brasas/poeira leves subindo no contraluz. */
export const Particulas: React.FC<Props> = ({ semente }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;

  const itens = useMemo(
    () =>
      Array.from({ length: 46 }, (_, i) => ({
        i,
        x: entre(semente, i * 5 + 1, 0, W),
        y: entre(semente, i * 5 + 2, 0.2, 1),
        tamanho: entre(semente, i * 5 + 3, 0.5, 1.6),
        vel: entre(semente, i * 5 + 4, 0.4, 1.6),
        fase: entre(semente, i * 5 + 5, 0, Math.PI * 2),
      })),
    [semente],
  );

  return (
    <svg
      width={W}
      height={H}
      viewBox={`0 0 ${W} ${H}`}
      style={{ position: "absolute", inset: 0, pointerEvents: "none" }}
    >
      {itens.map((p) => {
        const subida = (t * 34 * p.vel + p.y * H) % (H * 1.1);
        const y = H - subida;
        const x = p.x + Math.sin(t * (0.6 + p.vel * 0.4) + p.fase) * 46;
        const opacidade = 0.14 + 0.5 * Math.abs(Math.sin(t * (0.8 + p.vel) + p.fase));
        return (
          <g key={p.i} opacity={opacidade}>
            <circle cx={x} cy={y} r={10 * p.tamanho} fill="#ffb46b" opacity={0.16} />
            <circle cx={x} cy={y} r={2.6 * p.tamanho} fill="#ffe2a8" />
          </g>
        );
      })}
    </svg>
  );
};
