import React from "react";
import { AbsoluteFill, Easing } from "remotion";
import type { TipoCena } from "./types";

type Props = {
  tipo: TipoCena;
  /** Progresso da cena (0..1). */
  progresso: number;
  /** Quadro local, para o tremor. */
  frame: number;
  /** Indice da cena, para alternar a direcao do movimento. */
  indice?: number;
  children: React.ReactNode;
};

const ease = Easing.inOut(Easing.sin);

type Movimento = {
  zoomIni: number;
  zoomFim: number;
  panIni: number;
  panFim: number;
  tiltIni: number;
  tiltFim: number;
  rotIni: number;
  rotFim: number;
};

/**
 * Camera em movimento composto: zoom, pan lateral, tilt vertical e leve
 * rotacao variam por tipo e por cena (nao e so um zoom dobrado). O zoom minimo
 * cobre o pan para nunca revelar borda.
 */
export const Camera: React.FC<Props> = ({ tipo, progresso, frame, indice = 0, children }) => {
  const e = ease(Math.min(1, Math.max(0, progresso)));
  const alterna = indice % 2 === 0 ? 1 : -1;

  let mov: Movimento;
  switch (tipo) {
    case "abertura":
      mov = { zoomIni: 1.12, zoomFim: 1.2, panIni: -46, panFim: 22, tiltIni: 16, tiltFim: -8, rotIni: -0.7, rotFim: 0.25 };
      break;
    case "sinal":
      mov = { zoomIni: 1.14, zoomFim: 1.22, panIni: 48, panFim: -34, tiltIni: -10, tiltFim: 14, rotIni: 0.7, rotFim: -0.4 };
      break;
    case "ordem":
      mov = { zoomIni: 1.16, zoomFim: 1.25, panIni: 36, panFim: -42, tiltIni: -12, tiltFim: 18, rotIni: -0.5, rotFim: 0.55 };
      break;
    case "fecho":
      mov = { zoomIni: 1.16, zoomFim: 1.26, panIni: 12, panFim: -26, tiltIni: 6, tiltFim: -18, rotIni: 0.2, rotFim: -0.45 };
      break;
    default:
      mov = {
        zoomIni: 1.13,
        zoomFim: 1.22,
        panIni: 44 * alterna,
        panFim: -30 * alterna,
        tiltIni: 18 * alterna,
        tiltFim: -14 * alterna,
        rotIni: 0.55 * alterna,
        rotFim: -0.4 * alterna,
      };
  }

  const zoom = mov.zoomIni + (mov.zoomFim - mov.zoomIni) * e;
  const panX = mov.panIni + (mov.panFim - mov.panIni) * e;
  const tiltY = mov.tiltIni + (mov.tiltFim - mov.tiltIni) * e;
  const rot = mov.rotIni + (mov.rotFim - mov.rotIni) * e;
  const tremor = tipo === "ordem" || tipo === "fecho" ? 1.4 : 0.5;
  const shakeX = Math.sin(frame * 3.1 + indice) * tremor;
  const shakeY = Math.cos(frame * 4.7 + indice) * tremor;

  return (
    <AbsoluteFill
      style={{
        transform: `translate(${panX + shakeX}px, ${tiltY + shakeY}px) rotate(${rot}deg) scale(${zoom})`,
        transformOrigin: "50% 58%",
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
