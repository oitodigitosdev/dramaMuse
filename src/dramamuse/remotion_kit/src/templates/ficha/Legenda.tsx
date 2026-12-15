import React, { useMemo } from "react";
import { Easing, interpolate } from "remotion";
import { COR, DISPLAY } from "./Estilo";
import type { Palavra } from "./types";

type LegendaProps = {
  palavras: Palavra[];
  tempo: number;
  fps: number;
};

const POR_GRUPO = 3;
const FONTE = 82;
const LARGURA_UTIL = 936;

const medir = (texto: string, fonte: number) => texto.length * fonte * 0.62;

const fonteDoGrupo = (texto: string): number => {
  const largura = medir(texto, FONTE);
  if (largura <= LARGURA_UTIL) return FONTE;
  return Math.max(46, Math.floor((FONTE * LARGURA_UTIL) / largura));
};

/** Legenda karaokê palavra a palavra, no estilo de cartaz do canal. */
export const Legenda: React.FC<LegendaProps> = ({ palavras, tempo, fps }) => {
  const grupos = useMemo(() => {
    const saida: Palavra[][] = [];
    for (let i = 0; i < palavras.length; i += POR_GRUPO) {
      saida.push(palavras.slice(i, i + POR_GRUPO));
    }
    return saida.filter((g) => g.length > 0);
  }, [palavras]);

  if (!grupos.length) return null;

  let indice = grupos.findIndex((g, i) => {
    const fim = grupos[i + 1]?.[0]?.inicio_s ?? Number.POSITIVE_INFINITY;
    return tempo >= g[0].inicio_s && tempo < fim;
  });
  if (indice < 0) indice = tempo < grupos[0][0].inicio_s ? 0 : grupos.length - 1;

  const grupo = grupos[indice];
  const inicio = grupo[0].inicio_s;
  const localFrames = (tempo - inicio) * fps;
  const escala = interpolate(localFrames, [0, 4], [0.92, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  const opacidade = interpolate(localFrames, [0, 3], [0.92, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const texto = grupo.map((p) => p.palavra).join(" ");
  const fonte = fonteDoGrupo(texto);

  return (
    <div
      style={{
        position: "absolute",
        left: 72,
        right: 72,
        top: "81%",
        display: "flex",
        justifyContent: "center",
        pointerEvents: "none",
        opacity: opacidade,
        transform: `translateY(-50%) scale(${escala}) rotate(-1deg)`,
        transformOrigin: "50% 50%",
      }}
    >
      <div
        style={{
          maxWidth: LARGURA_UTIL,
          display: "flex",
          flexWrap: "wrap",
          justifyContent: "center",
          gap: `8px ${fonte * 0.26}px`,
          fontFamily: DISPLAY,
          fontWeight: 900,
          fontSize: fonte,
          lineHeight: 1.14,
          letterSpacing: "2px",
          textAlign: "center",
          textTransform: "uppercase",
        }}
      >
        {grupo.map((p, i) => {
          const ativa = tempo + 0.001 >= p.inicio_s && tempo < p.fim_s + 0.05;
          const passada = tempo >= p.fim_s;
          return (
            <span
              key={`${p.inicio_s}-${i}`}
              style={{
                color: ativa ? COR.vermelho : passada ? COR.papel : COR.papelFosco,
                opacity: ativa ? 1 : 0.9,
                WebkitTextStroke: `10px ${COR.preto}`,
                paintOrder: "stroke fill",
                textShadow: "0 6px 22px rgba(0,0,0,0.95)",
                display: "inline-block",
                transform: ativa ? "scale(1.06)" : "scale(1)",
              }}
            >
              {p.palavra}
            </span>
          );
        })}
      </div>
    </div>
  );
};
