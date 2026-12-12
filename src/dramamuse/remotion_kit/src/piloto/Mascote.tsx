import React from "react";
import { Img, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import type { Expressao, Olhando, Pose } from "./types";

type MascoteProps = {
  src: string;
  expressao: Expressao;
  pose: Pose;
  olhando: Olhando;
  espelhar?: boolean;
  /** Duração local da cena (frames), para o deslocamento horizontal. */
  frames: number;
};

/** Direção do movimento/olhar: as poses de lado olham para a direita. */
const direcao = (olhando: Olhando): number =>
  olhando === "esq" ? -1 : olhando === "dir" ? 1 : 0;

/** Avanço por passo: anda 1 "pé" por ciclo, com a curva do contato no chão. */
const avancoPorPasso = (t: number, passo: number, passoPx: number): number => {
  const passos = t / passo;
  const inteiros = Math.floor(passos);
  const fase = passos - inteiros;
  const curva = fase - Math.sin(2 * Math.PI * fase) / (2 * Math.PI);
  return (inteiros + curva) * passoPx;
};

/** Balanço vertical do corpo: ±`amplitude` px a cada passo (sobe no meio). */
export const balancoVertical = (t: number, passo: number, amplitude: number): number =>
  amplitude * Math.abs(Math.sin((Math.PI * t) / passo));

/** Rotação do corpo: ±2° acompanhando o lado do passo. */
export const balancoRotacao = (t: number, passo: number, graus: number): number =>
  graus * Math.sin((2 * Math.PI * t) / (2 * passo));

/**
 * Pose de andar/correr: balanço vertical + rotação obrigatórios e avanço
 * proporcional ao passo (rápido no meio, quase parado no contato do pé).
 */
const movimento = (
  pose: Pose,
  t: number,
  olhando: Olhando,
): { bob: number; rotacao: number; deriva: number; passo: number } => {
  if (pose === "andando") {
    return {
      bob: balancoVertical(t, 0.3, 10),
      rotacao: balancoRotacao(t, 0.3, 2),
      deriva: avancoPorPasso(t, 0.3, 24) * direcao(olhando),
      passo: 0.3,
    };
  }
  if (pose === "correndo") {
    return {
      bob: balancoVertical(t, 0.22, 14),
      rotacao: balancoRotacao(t, 0.22, 2),
      deriva: avancoPorPasso(t, 0.22, 52) * direcao(olhando),
      passo: 0.22,
    };
  }
  return { bob: 0, rotacao: 0, deriva: 0, passo: 0 };
};

/** Poeira levantada atrás das patas, em ciclo com o passo. */
const Poeira: React.FC<{ face: number; t: number; passo: number }> = ({ face, t, passo }) => {
  const puffs = [0, 1, 2, 3].map((i) => {
    const bruto = t / passo - i * 0.25;
    const fase = bruto - Math.floor(bruto);
    const x = -face * (16 + fase * 70);
    const raio = 5 + fase * 11;
    return { x, raio, opacidade: (1 - fase) * 0.38, bottom: 4 + fase * 14 };
  });
  return (
    <>
      {puffs.map((p, i) => (
        <div
          key={`poeira-${i}`}
          style={{
            position: "absolute",
            left: `calc(50% + ${p.x}px)`,
            bottom: p.bottom,
            width: p.raio * 2,
            height: p.raio * 1.4,
            transform: "translate(-50%, 50%)",
            borderRadius: "50%",
            background: "rgba(196,176,138,1)",
            opacity: p.opacidade,
            filter: "blur(3px)",
            pointerEvents: "none",
          }}
        />
      ))}
    </>
  );
};

/** Linhas de velocidade da corrida: 6 traços translúcidos na metade de trás. */
const LinhasVelocidade: React.FC<{ face: number; t: number; passo: number }> = ({
  face,
  t,
  passo,
}) => (
  <>
    {Array.from({ length: 6 }, (_, i) => {
      const fase = (t / passo + i * 0.37) % 1;
      const comprimento = 44 + (i % 3) * 28;
      const topo = `${24 + i * 10}%`;
      const desvio = fase * 34;
      const x = face > 0 ? -comprimento - desvio : 34 + desvio;
      return (
        <div
          key={`linha-${i}`}
          style={{
            position: "absolute",
            left: `${x}px`,
            top: topo,
            width: comprimento,
            height: 3,
            borderRadius: 2,
            background: "rgba(240,240,240,0.95)",
            opacity: 0.25,
            filter: "blur(1px)",
            pointerEvents: "none",
          }}
        />
      );
    })}
  </>
);

export const Mascote: React.FC<MascoteProps> = ({
  src,
  expressao,
  pose,
  olhando,
  espelhar = false,
  frames,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;

  // Respiração contínua: escala 1 ↔ 1.012 em 2,5 s.
  const respira = 1 + 0.006 * (0.5 + 0.5 * Math.sin((t / 2.5) * Math.PI * 2));

  const { bob, rotacao, deriva, passo } = movimento(pose, t, olhando);
  const face = (espelhar ? -1 : 1) * direcao(olhando);

  // Tremor de 2 px no pavor e no grito.
  const tremor =
    expressao === "pavor" || expressao === "grito" ? Math.sin(frame * 3.1) * 2 : 0;

  return (
    <div style={{ position: "absolute", inset: 0 }}>
      {pose === "correndo" ? (
        <>
          <LinhasVelocidade face={face} t={t} passo={passo} />
          <Poeira face={face} t={t} passo={passo} />
        </>
      ) : null}
      <Img
        src={staticFile(src)}
        style={{
          position: "absolute",
          inset: 0,
          width: "100%",
          height: "100%",
          objectFit: "contain",
          objectPosition: "50% 100%",
          transformOrigin: "50% 100%",
          transform:
            `translate(${deriva + tremor}px, ${-bob}px) ` +
            `rotate(${rotacao}deg) scale(${respira}) scaleX(${espelhar ? -1 : 1})`,
        }}
      />
    </div>
  );
};
