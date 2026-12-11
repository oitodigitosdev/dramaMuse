import React from "react";
import { AbsoluteFill, Img, staticFile } from "remotion";

type FundoProps = {
  imagem: string;
  /** Progresso da cena de 0 a 1. */
  progresso: number;
  /** Varia o sentido do pan entre cenas. */
  variacao?: number;
};

/** Fundo em movimento contínuo: zoom lento + pan mínimo, tom de xilogravura. */
export const Fundo: React.FC<FundoProps> = ({
  imagem,
  progresso,
  variacao = 0,
}) => {
  const zoom = 1.08 + progresso * 0.09;
  const direcao = variacao % 2 === 0 ? 1 : -1;
  const desvioX = direcao * (progresso - 0.5) * 34;
  const desvioY = Math.sin(progresso * Math.PI * 2) * 9;

  return (
    <AbsoluteFill style={{ backgroundColor: "#000000", overflow: "hidden" }}>
      <Img
        src={staticFile(imagem)}
        style={{
          width: "100%",
          height: "100%",
          objectFit: "cover",
          transform: `translate(${desvioX}px, ${desvioY}px) scale(${zoom})`,
          filter: "grayscale(0.55) sepia(0.28) contrast(1.32) brightness(0.62)",
        }}
      />
      <AbsoluteFill
        style={{
          background:
            "linear-gradient(180deg, rgba(0,0,0,0.62) 0%, rgba(0,0,0,0.12) 32%, rgba(0,0,0,0.28) 62%, rgba(0,0,0,0.88) 100%)",
        }}
      />
    </AbsoluteFill>
  );
};
