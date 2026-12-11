import React from "react";
import { Easing, Img, interpolate, staticFile } from "remotion";
import { COR } from "./Estilo";

type CriaturaProps = {
  imagem: string;
  /** Progresso da cena de 0 a 1. */
  progresso: number;
  /** Frames decorridos da cena (para respiração e entrada). */
  localFrame: number;
  /** Opacidade/força da figura na cena. */
  presenca?: number;
  /** Altura em fração do quadro. */
  altura?: number;
  /** Posição horizontal em fração do quadro. */
  x?: number;
  /** Base vertical em fração do quadro. */
  baseY?: number;
  /** Espelha horizontalmente. */
  espelhar?: boolean;
  /** Modo silhueta (abertura): só a sombra com olhos vermelhos. */
  silhueta?: boolean;
};

/** A criatura respira e flutua; a entrada sobe do escuro. */
export const Criatura: React.FC<CriaturaProps> = ({
  imagem,
  progresso,
  localFrame,
  presenca = 1,
  altura = 0.52,
  x = 0.5,
  baseY = 1.04,
  espelhar = false,
  silhueta = false,
}) => {
  const entrada = interpolate(localFrame, [0, 18], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  const respira = 1 + Math.sin(progresso * Math.PI * 6) * 0.018;
  const flutua = Math.sin(progresso * Math.PI * 4) * 10;
  const zoom = (0.94 + progresso * 0.08) * respira;

  return (
    <div
      style={{
        position: "absolute",
        left: `${x * 100}%`,
        top: `${baseY * 100}%`,
        height: `${altura * 100}%`,
        transform: `translate(-50%, -100%) translateY(${(1 - entrada) * 90 + flutua}px) scaleX(${espelhar ? -1 : 1}) scale(${zoom})`,
        opacity: entrada * presenca,
        filter: silhueta
          ? "brightness(0) drop-shadow(0 0 26px rgba(193,18,31,0.35))"
          : "grayscale(0.6) sepia(0.3) contrast(1.4) brightness(0.86) drop-shadow(0 24px 40px rgba(0,0,0,0.8))",
      }}
    >
      <Img
        src={staticFile(imagem)}
        style={{ height: "100%", width: "100%", objectFit: "contain" }}
      />
      {silhueta ? (
        <>
          <div
            style={{
              position: "absolute",
              left: "38%",
              top: "16%",
              width: 26,
              height: 10,
              borderRadius: "50%",
              backgroundColor: COR.vermelho,
              boxShadow: "0 0 22px 6px rgba(193,18,31,0.75)",
            }}
          />
          <div
            style={{
              position: "absolute",
              left: "54%",
              top: "16%",
              width: 26,
              height: 10,
              borderRadius: "50%",
              backgroundColor: COR.vermelho,
              boxShadow: "0 0 22px 6px rgba(193,18,31,0.75)",
            }}
          />
        </>
      ) : null}
    </div>
  );
};
