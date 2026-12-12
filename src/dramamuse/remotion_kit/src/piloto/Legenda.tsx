import React, { useMemo } from "react";
import { Easing, interpolate } from "remotion";
import type { CenaCfg, Palavra } from "./types";

type LegendaProps = {
  palavras: Palavra[];
  cena: CenaCfg;
  tempo: number;
  fps: number;
};

type Grupo = {
  palavras: Palavra[];
  inicio: number;
  fim: number;
};

const pontuacao = /[.!?,;:—–-]$/;

const agrupar = (palavras: Palavra[], cena: CenaCfg): Grupo[] => {
  const grupos: Grupo[] = [];
  let atual: Palavra[] = [];

  const fechar = () => {
    if (!atual.length) return;
    grupos.push({ palavras: atual, inicio: atual[0].ini, fim: atual[atual.length - 1].fim });
    atual = [];
  };

  for (const p of palavras) {
    atual.push(p);
    const quebra = atual.length >= 3 || (atual.length >= 2 && pontuacao.test(p.t));
    if (quebra) fechar();
  }
  fechar();
  return grupos.filter((g) => g.inicio < cena.fim && g.fim > cena.ini);
};

const FONTE_BASE = 84;
const LARGURA_UTIL = 1000; // 1080 - margens de 40px
const LIMITE_LARGURA = 0.92;

/** Largura aproximada em px de uma linha em Arial Black maiúscula. */
const medirLinha = (texto: string, fonte: number) => texto.length * fonte * 0.62;

const fonteDaFrase = (texto: string): number => {
  const largura = medirLinha(texto, FONTE_BASE);
  const limite = LARGURA_UTIL * LIMITE_LARGURA;
  if (largura <= limite) return FONTE_BASE;
  return Math.max(48, Math.floor((FONTE_BASE * limite) / largura));
};

export const Legenda: React.FC<LegendaProps> = ({ palavras, cena, tempo, fps }) => {
  const grupos = useMemo(() => agrupar(palavras, cena), [palavras, cena.ini, cena.fim]);
  const chaves = useMemo(
    () => new Set((cena.palavras_chave ?? []).map((p) => p.toLowerCase().replace(/[^a-z0-9]/g, ""))),
    [cena.palavras_chave],
  );

  if (!grupos.length) return null;

  const encontrado = grupos.findIndex((g, i) => {
    const fim = Math.min(grupos[i + 1]?.inicio ?? cena.fim, cena.fim);
    return tempo >= g.inicio && tempo < fim;
  });
  // Antes da primeira fala, a legenda já mostra o primeiro grupo: o 1º quadro
  // do vídeo nunca fica sem texto (retenção).
  const primeiraCena = cena.ini <= 1e-6;
  const indice = encontrado >= 0 ? encontrado : primeiraCena && tempo < grupos[0].inicio ? 0 : -1;
  if (indice < 0) return null;

  const grupo = grupos[indice];
  // A cena que abre o vídeo entra com a legenda pronta e nítida no quadro 0.
  const abreOVideo = primeiraCena && indice === 0;
  const localFrames = Math.max(0, (tempo - grupo.inicio) * fps);
  const escala = abreOVideo
    ? 1
    : interpolate(localFrames, [0, 4], [0.96, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
        easing: Easing.out(Easing.cubic),
      });
  const opacidade = abreOVideo
    ? 1
    : interpolate(localFrames, [0, 2], [0.35, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      });

  let indiceAtivo = -1;
  grupo.palavras.forEach((p, i) => {
    if (tempo + 0.001 >= p.ini) indiceAtivo = i;
  });

  const fonte = fonteDaFrase(grupo.palavras.map((p) => p.t).join(" "));
  const centroY = (cena.legenda?.y ?? 0.86) * 100;

  return (
    <div
      style={{
        position: "absolute",
        left: 40,
        right: 40,
        top: `${centroY}%`,
        display: "flex",
        justifyContent: "center",
        pointerEvents: "none",
        opacity: opacidade,
        transform: `translateY(-50%) scale(${escala})`,
        transformOrigin: "50% 50%",
      }}
    >
      <div
        style={{
          maxWidth: LARGURA_UTIL,
          display: "flex",
          flexWrap: "wrap",
          justifyContent: "center",
          gap: `0 ${fonte * 0.24}px`,
          fontFamily: '"Arial Black", Arial, Helvetica, sans-serif',
          fontWeight: 900,
          fontSize: fonte,
          lineHeight: 1.12,
          letterSpacing: "1px",
          textAlign: "center",
          textTransform: "uppercase",
        }}
      >
        {grupo.palavras.map((p, i) => {
          const limpa = p.t.toLowerCase().replace(/[^a-z0-9]/g, "");
          const ativa = i === indiceAtivo;
          const cor = ativa ? "#ffe08a" : chaves.has(limpa) ? "#ff3b30" : "#ffffff";
          return (
            <span
              key={`${p.ini}-${i}`}
              style={{
                color: cor,
                WebkitTextStroke: "8px #000000",
                paintOrder: "stroke fill",
                textShadow: "0 4px 16px rgba(0,0,0,0.85)",
                display: "inline-block",
              }}
            >
              {p.t}
            </span>
          );
        })}
      </div>
    </div>
  );
};
