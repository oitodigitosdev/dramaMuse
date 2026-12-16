import React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import { pulso } from "./Camera";

type Props = {
  /** Texto da ordem: o Python garante caixa alta. */
  ordem: string;
  /** Segundos desde o inicio da cena da ordem. */
  local_s: number;
};

const MAX_CHARS_LINHA = 13;

const quebrar = (texto: string): string[] => {
  const palavras = texto.trim().split(/\s+/).filter(Boolean);
  const linhas: string[] = [];
  let atual = "";
  for (const palavra of palavras) {
    const candidato = atual ? `${atual} ${palavra}` : palavra;
    if (candidato.length > MAX_CHARS_LINHA && atual) {
      linhas.push(atual);
      atual = palavra;
    } else {
      atual = candidato;
    }
  }
  if (atual) linhas.push(atual);
  return linhas.length ? linhas : [texto];
};

/** A ORDEM em caixa alta vermelha, pulsando. */
export const Ordem: React.FC<Props> = ({ ordem, local_s }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const linhas = quebrar(ordem.toUpperCase());
  const maior = linhas.reduce((m, l) => Math.max(m, l.length), 1);
  const base = maior <= 8 ? 148 : maior <= 11 ? 118 : 96;
  // Nao deixa a ordem encostar na legenda nem estourar a largura segura.
  const porAltura = Math.floor(660 / (linhas.length * 1.06));
  const porLargura = Math.floor(900 / Math.max(1, maior * 0.68));
  const fonte = Math.max(56, Math.min(base, porAltura, porLargura));
  const escala = pulso(local_s, 2.0, 0.05) * (1 + 0.02 * Math.sin((frame / fps) * 19));
  const brilho = 0.55 + 0.45 * Math.abs(Math.sin(local_s * Math.PI * 2 * 2.0));

  return (
    <div
      style={{
        position: "absolute",
        left: 64,
        right: 64,
        top: "27%",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: 6,
        pointerEvents: "none",
        transform: `translateY(-50%) scale(${escala})`,
        transformOrigin: "50% 50%",
      }}
    >
      <span
        style={{
          marginBottom: 18,
          fontFamily: '"Arial Black", Arial, Helvetica, sans-serif',
          fontWeight: 900,
          fontSize: 32,
          letterSpacing: "12px",
          color: "#ffd9a8",
          textShadow: "0 4px 16px rgba(0,0,0,0.95)",
        }}
      >
        THE ORDER
      </span>
      {linhas.map((linha, i) => (
        <span
          key={`${linha}-${i}`}
          style={{
            fontFamily: '"Arial Black", Arial, Helvetica, sans-serif',
            fontWeight: 900,
            fontSize: fonte,
            lineHeight: 1.02,
            letterSpacing: "1px",
            color: "#ff2b1f",
            WebkitTextStroke: "9px #1a0305",
            paintOrder: "stroke fill",
            textShadow: `0 0 ${28 * brilho}px rgba(255,40,20,${0.55 * brilho}), 0 10px 26px rgba(0,0,0,0.9)`,
            textAlign: "center",
          }}
        >
          {linha}
        </span>
      ))}
    </div>
  );
};
