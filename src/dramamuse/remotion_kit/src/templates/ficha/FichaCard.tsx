import React from "react";
import { Easing, interpolate } from "remotion";
import { COR, DISPLAY, SERIF, moldura } from "./Estilo";
import type { Criatura } from "./types";

const easeOut = Easing.out(Easing.cubic);

type BarraAmeacaProps = {
  nivel: number;
  /** Progresso do preenchimento de 0 a 1. */
  progresso: number;
};

/** Cinco blocos que enchem da esquerda para a direita. */
export const BarraAmeaca: React.FC<BarraAmeacaProps> = ({ nivel, progresso }) => {
  const cheio = Math.max(0, Math.min(5, Math.round(nivel)));
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
      <div style={{ display: "flex", gap: 8 }}>
        {[0, 1, 2, 3, 4].map((i) => {
          const inicio = i / 5;
          const preenchido = interpolate(progresso, [inicio, inicio + 0.2], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          });
          const ativo = i < cheio;
          return (
            <div
              key={i}
              style={{
                width: 54,
                height: 30,
                border: `2px solid ${ativo ? COR.vermelho : COR.papelFosco}`,
                backgroundColor: ativo
                  ? `rgba(193,18,31,${0.25 + 0.75 * preenchido})`
                  : "rgba(239,230,210,0.06)",
                transform: `skewX(-12deg) scaleY(${0.9 + 0.1 * preenchido})`,
                boxShadow: ativo ? "0 0 14px rgba(193,18,31,0.5)" : "none",
              }}
            />
          );
        })}
      </div>
      <span
        style={{
          fontFamily: DISPLAY,
          fontWeight: 900,
          fontSize: 38,
          color: COR.papel,
          letterSpacing: "2px",
        }}
      >
        {cheio}/5
      </span>
    </div>
  );
};

type FichaCardProps = {
  criatura: Criatura;
  localFrame: number;
  fps: number;
};

/** A ficha "CLASSIFIED": nome, origem, ameaça e aparência/sinais. */
export const FichaCard: React.FC<FichaCardProps> = ({ criatura, localFrame, fps }) => {
  const t = localFrame / fps;
  const entrada = interpolate(localFrame, [0, 16], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: easeOut,
  });
  const barraProgresso = interpolate(t, [0.9, 2.1], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const linhas = criatura.linhas ?? [];

  return (
    <div
      style={{
        ...moldura,
        position: "absolute",
        left: "50%",
        top: "29%",
        width: "86%",
        transform: `translate(-50%, -50%) translateY(${(1 - entrada) * 70}px) rotate(-0.6deg)`,
        opacity: entrada,
        padding: "34px 38px 40px",
      }}
    >
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "baseline",
          borderBottom: `2px solid rgba(239,230,210,0.35)`,
          paddingBottom: 12,
        }}
      >
        <span
          style={{
            fontFamily: DISPLAY,
            fontWeight: 900,
            fontSize: 24,
            letterSpacing: "9px",
            color: COR.vermelho,
          }}
        >
          CLASSIFIED
        </span>
        <span
          style={{
            fontFamily: SERIF,
            fontSize: 22,
            letterSpacing: "4px",
            color: COR.papelFosco,
          }}
        >
          MONSTER FILE
        </span>
      </div>

      <div
        style={{
          marginTop: 20,
          fontFamily: SERIF,
          fontWeight: 700,
          fontSize: 70,
          lineHeight: 0.96,
          textTransform: "uppercase",
          color: COR.papel,
          textShadow: "3px 3px 0 rgba(0,0,0,0.7)",
          wordBreak: "break-word",
        }}
      >
        {criatura.nome}
      </div>

      <div
        style={{
          marginTop: 16,
          paddingTop: 14,
          borderTop: `1px solid rgba(239,230,210,0.22)`,
          fontFamily: SERIF,
          fontStyle: "italic",
          fontSize: 37,
          lineHeight: 1.32,
          color: COR.papelFosco,
          letterSpacing: "0.5px",
        }}
      >
        <span style={{ color: COR.vermelho, fontWeight: 700 }}>ORIGIN: </span>
        {criatura.origem}
      </div>

      <div style={{ marginTop: 26 }}>
        <div
          style={{
            fontFamily: DISPLAY,
            fontWeight: 900,
            fontSize: 24,
            letterSpacing: "7px",
            color: COR.vermelho,
            marginBottom: 12,
          }}
        >
          THREAT LEVEL
        </div>
        <BarraAmeaca nivel={criatura.ameaca} progresso={barraProgresso} />
      </div>

      <div style={{ marginTop: 16, display: "flex", flexDirection: "column", gap: 14 }}>
        {linhas.map((linha, i) => {
          const atraso = 1.6 + i * 0.75;
          const aparece = interpolate(t, [atraso, atraso + 0.35], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
            easing: easeOut,
          });
          return (
            <div
              key={i}
              style={{
                display: "flex",
                gap: 14,
                alignItems: "flex-start",
                opacity: aparece,
                transform: `translateX(${(1 - aparece) * -26}px)`,
              }}
            >
              <span
                style={{
                  flex: "0 0 auto",
                  marginTop: 6,
                  width: 14,
                  height: 14,
                  backgroundColor: COR.vermelho,
                  transform: "rotate(45deg)",
                }}
              />
              <span
                style={{
                  fontFamily: SERIF,
                  fontSize: linhas.length > 3 ? 33 : 40,
                  lineHeight: 1.25,
                  color: COR.papel,
                  wordBreak: "break-word",
                }}
              >
                {linha}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
};
