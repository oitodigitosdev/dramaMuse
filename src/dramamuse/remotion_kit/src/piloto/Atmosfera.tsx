import React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import type { BrilhoCfg } from "./types";

/** Flicker irregular mas deterministico (soma de senos + quedas por seed). */
const flicker = (frame: number, fps: number): number => {
  const t = frame / fps;
  const base = 0.72 + 0.14 * Math.sin(t * 11.3) + 0.09 * Math.sin(t * 23.7 + 1.2);
  const queda = Math.sin(t * 2.1 + 0.7) > 0.985 ? -0.28 : 0;
  return Math.min(1, Math.max(0.25, base + queda));
};

export const Brilho: React.FC<{ brilho: BrilhoCfg }> = ({ brilho }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const opacidade = brilho.pisca ? flicker(frame, fps) : 0.85;
  const raio = brilho.raio * 1080;

  return (
    <div
      style={{
        position: "absolute",
        left: brilho.x * 1080,
        top: brilho.y * 1920,
        width: raio * 2,
        height: raio * 2,
        transform: "translate(-50%, -50%)",
        opacity: opacidade,
        pointerEvents: "none",
        mixBlendMode: "screen",
      }}
    >
      <div
        style={{
          position: "absolute",
          inset: 0,
          borderRadius: "50%",
          background: `radial-gradient(circle, ${brilho.cor} 0%, ${brilho.cor}66 30%, ${brilho.cor}00 68%)`,
          filter: "blur(18px)",
        }}
      />
      <div
        style={{
          position: "absolute",
          left: "50%",
          top: "50%",
          width: raio * 0.22,
          height: raio * 0.22,
          transform: "translate(-50%, -50%)",
          borderRadius: "50%",
          background: brilho.cor,
          filter: "blur(8px)",
        }}
      />
    </div>
  );
};

/** Vinheta + grao de papel animado. */
export const Atmosfera: React.FC = () => {
  const frame = useCurrentFrame();
  return (
    <>
      <AbsoluteFill
        style={{
          pointerEvents: "none",
          background:
            "radial-gradient(ellipse at 50% 44%, rgba(0,0,0,0) 30%, rgba(0,0,0,0.22) 60%, rgba(0,0,0,0.78) 100%)",
        }}
      />
      <svg
        width={1080}
        height={1920}
        viewBox="0 0 1080 1920"
        style={{ position: "absolute", inset: 0, pointerEvents: "none" }}
      >
        <filter id="piloto-grao">
          <feTurbulence
            type="fractalNoise"
            baseFrequency="0.9"
            numOctaves={2}
            seed={Math.floor(frame / 3) % 100}
            stitchTiles="stitch"
          />
          <feColorMatrix type="saturate" values="0" />
        </filter>
        <rect width={1080} height={1920} filter="url(#piloto-grao)" opacity={0.06} />
      </svg>
    </>
  );
};
