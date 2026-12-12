import React from "react";
import { AbsoluteFill, Easing, interpolate } from "remotion";

/** Paleta do canal: xilogravura sombria, preto/off-white com acento vermelho. */
export const COR = {
  preto: "#0a0908",
  carvao: "#151311",
  papel: "#efe6d2",
  papelFosco: "#d8cdb4",
  vermelho: "#c1121f",
  vermelhoEscuro: "#7d0a12",
  tinta: "#1b1713",
} as const;

export const SERIF = 'Georgia, "Times New Roman", "DejaVu Serif", serif';
export const DISPLAY = '"Arial Black", Arial, Helvetica, sans-serif';

/** Linhas finas irregulares: sugere a fibra da madeira entalhada. */
export const texturaXilo: React.CSSProperties = {
  backgroundImage: [
    "repeating-linear-gradient(91deg, rgba(0,0,0,0.16) 0 1px, rgba(0,0,0,0) 1px 5px)",
    "repeating-linear-gradient(2deg, rgba(0,0,0,0.10) 0 1px, rgba(0,0,0,0) 1px 7px)",
    "repeating-linear-gradient(147deg, rgba(0,0,0,0.07) 0 2px, rgba(0,0,0,0) 2px 11px)",
  ].join(", "),
};

/** Borda dupla torta, como moldura impressa. */
export const moldura: React.CSSProperties = {
  border: `3px solid ${COR.papel}`,
  outline: `1px solid ${COR.papelFosco}`,
  outlineOffset: 7,
  backgroundColor: "rgba(10,9,8,0.82)",
  boxShadow: "0 18px 40px rgba(0,0,0,0.55)",
};

export const Grao: React.FC = () => (
  <AbsoluteFill
    style={{
      ...texturaXilo,
      opacity: 0.55,
      mixBlendMode: "multiply",
      pointerEvents: "none",
    }}
  />
);

export const Vinheta: React.FC = () => (
  <AbsoluteFill
    style={{
      background:
        "radial-gradient(ellipse at 50% 46%, rgba(0,0,0,0) 38%, rgba(0,0,0,0.55) 78%, rgba(0,0,0,0.92) 100%)",
      pointerEvents: "none",
    }}
  />
);

type CarimboProps = {
  texto: string;
  /** Início absoluto (s). */
  inicio_s: number;
  /** Tempo absoluto (s). */
  tempo: number;
  fps: number;
  giro?: number;
  esquerda?: string;
  topo?: string;
  tamanho?: number;
};

/** Carimbo vermelho de tinta: entra batendo, com halo e leve tremor. */
export const Carimbo: React.FC<CarimboProps> = ({
  texto,
  inicio_s,
  tempo,
  fps,
  giro = -11,
  esquerda = "50%",
  topo = "24%",
  tamanho = 128,
}) => {
  const local = Math.round((tempo - inicio_s) * fps);
  if (local < 0) return null;
  const entra = interpolate(local, [0, 7, 11], [2.4, 0.94, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  const opacidade = interpolate(local, [0, 4], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const tremor = local < 14 ? (14 - local) / 14 : 0;
  const desvioX = Math.sin(local * 2.3) * 5 * tremor;
  const desvioY = Math.cos(local * 3.1) * 4 * tremor;

  return (
    <div
      style={{
        position: "absolute",
        left: esquerda,
        top: topo,
        transform: `translate(-50%, -50%) rotate(${giro}deg) scale(${entra}) translate(${desvioX}px, ${desvioY}px)`,
        opacity: opacidade,
        padding: "10px 26px 6px",
        border: `7px double ${COR.vermelho}`,
        borderRadius: 4,
        color: COR.vermelho,
        fontFamily: DISPLAY,
        fontWeight: 900,
        fontSize: tamanho,
        letterSpacing: "6px",
        lineHeight: 1,
        textTransform: "uppercase",
        textShadow: `0 0 22px rgba(193,18,31,0.45)`,
        backgroundColor: "rgba(10,9,8,0.28)",
        filter: "contrast(1.1) saturate(1.15)",
        whiteSpace: "nowrap",
      }}
    >
      {texto}
    </div>
  );
};
