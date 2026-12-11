import React from "react";
import { AbsoluteFill, Easing } from "remotion";
import type { TipoCena } from "./types";

type Props = {
  tipo: TipoCena;
  /** Progresso da cena (0..1). */
  progresso: number;
  /** Quadro local, para o tremor. */
  frame: number;
  children: React.ReactNode;
};

const ease = Easing.inOut(Easing.sin);

/**
 * Camera sempre em movimento: o tipo da cena escolhe o pan e o push, e nunca
 * ha um quadro parado (o zoom minimo ja e 1,06).
 */
export const Camera: React.FC<Props> = ({ tipo, progresso, frame, children }) => {
  const e = ease(Math.min(1, Math.max(0, progresso)));
  const direcao = tipo === "lenda" || tipo === "abertura" ? 1 : -1;
  const pushIni = tipo === "fecho" ? 1.14 : 1.05;
  const pushFim = tipo === "fecho" ? 1.22 : tipo === "sinal" ? 1.13 : 1.09;
  const zoom = pushIni + (pushFim - pushIni) * e;
  const pan = direcao * (e - 0.5) * 46;
  const sobe = Math.sin(e * Math.PI) * 10;
  const tremor = tipo === "ordem" || tipo === "fecho" ? 1.6 : 0.6;
  const shakeX = Math.sin(frame * 3.1) * tremor;
  const shakeY = Math.cos(frame * 4.7) * tremor;

  return (
    <AbsoluteFill
      style={{
        transform: `translate(${pan + shakeX}px, ${sobe + shakeY}px) scale(${zoom})`,
        transformOrigin: "50% 62%",
        overflow: "hidden",
      }}
    >
      {children}
    </AbsoluteFill>
  );
};

/** Escala pulsante usada pela ordem em caixa alta. */
export const pulso = (t: number, frequencia = 2.2, amplitude = 0.055): number =>
  1 + Math.sin(t * Math.PI * 2 * frequencia) * amplitude;
