import React from "react";
import { Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import type { PalavraAtlas } from "./types";

type Props = { palavras: PalavraAtlas[] };

const fontePorPalavra = (palavra: string): number => {
  const n = palavra.length;
  if (n <= 6) return 148;
  if (n <= 9) return 124;
  if (n <= 13) return 100;
  return 80;
};

/** Legenda grande, uma palavra por vez, com pop de entrada. */
export const Legenda: React.FC<Props> = ({ palavras }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const tempo = frame / fps;
  const lista = palavras ?? [];

  let ativa = -1;
  for (let i = 0; i < lista.length; i++) {
    if (tempo + 1e-6 >= lista[i].inicio_s && tempo < lista[i].fim_s + 0.12) ativa = i;
  }
  if (ativa < 0) return null;

  const palavra = lista[ativa];
  const localFrames = (tempo - palavra.inicio_s) * fps;
  const escala = interpolate(localFrames, [0, 5], [0.88, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.back(1.7)),
  });
  const fonte = fontePorPalavra(palavra.palavra);
  const texto = palavra.palavra.toUpperCase();

  return (
    <div
      style={{
        position: "absolute",
        left: 64,
        right: 64,
        top: "76%",
        display: "flex",
        justifyContent: "center",
        pointerEvents: "none",
        transform: `translateY(-50%) scale(${escala})`,
        transformOrigin: "50% 50%",
      }}
    >
      <span
        style={{
          maxWidth: "100%",
          fontFamily: '"Arial Black", Arial, Helvetica, sans-serif',
          fontWeight: 900,
          fontSize: fonte,
          lineHeight: 1.02,
          letterSpacing: "2px",
          textAlign: "center",
          color: "#fff8e8",
          WebkitTextStroke: "11px #14060a",
          paintOrder: "stroke fill",
          textShadow: "0 10px 30px rgba(0,0,0,0.95)",
        }}
      >
        {texto}
      </span>
    </div>
  );
};
