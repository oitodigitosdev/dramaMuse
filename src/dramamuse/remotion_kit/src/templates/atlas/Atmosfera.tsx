import React from "react";
import { AbsoluteFill } from "remotion";
import type { TipoCena } from "./types";

type Props = { tipo: TipoCena };

/**
 * Camada de ar por cena: neblina quente de por do sol nas cenas de lenda e um
 * veu avermelhado no sinal/ordem. Nada cobre o rodape de forma clara.
 */
export const Atenuacao: React.FC<Props> = ({ tipo }) => {
  const cor =
    tipo === "ordem" || tipo === "fecho"
      ? "rgba(150,24,10,0.10)"
      : tipo === "sinal"
        ? "rgba(255,150,70,0.07)"
        : "rgba(255,120,40,0.05)";
  return (
    <AbsoluteFill
      style={{
        pointerEvents: "none",
        background: `linear-gradient(to bottom, ${cor} 0%, rgba(0,0,0,0) 45%, rgba(0,0,0,0) 78%, rgba(0,0,0,0.16) 100%)`,
        mixBlendMode: "screen",
      }}
    />
  );
};
