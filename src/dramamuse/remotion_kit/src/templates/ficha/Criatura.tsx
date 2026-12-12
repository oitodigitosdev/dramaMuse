import React from "react";
import { Easing, Img, interpolate, staticFile } from "remotion";

type CriaturaProps = {
  imagem: string;
  /** Progresso da cena de 0 a 1. */
  progresso: number;
  /** Frames decorridos da cena (para respiração e entrada). */
  localFrame: number;
  /** Opacidade/força da figura na cena. */
  presenca?: number;
  destaque?: boolean;
  /** Altura em fração do quadro. */
  altura?: number;
  /** Posição horizontal em fração do quadro. */
  x?: number;
  /** Base vertical em fração do quadro. */
  baseY?: number;
  /** Espelha horizontalmente. */
  espelhar?: boolean;
  /** Oculta os detalhes da criatura. */
  silhueta?: boolean;
};

/** A criatura respira e flutua; a entrada sobe do escuro. */
export const Criatura: React.FC<CriaturaProps> = ({
  imagem,
  progresso,
  localFrame,
  presenca = 1,
  destaque = false,
  altura = 0.52,
  x = 0.5,
  baseY = 1.04,
  espelhar = false,
  silhueta = false,
}) => {
  // Entrada curta e sem apagar: a criatura ja aparece no frame zero.
  const entrada = interpolate(localFrame, [0, 12], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  const visivel = 0.9 + 0.1 * entrada;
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
        width: destaque ? "88%" : undefined,
        transform: `translate(-50%, -100%) translateY(${(1 - entrada) * 60 + flutua}px) scaleX(${espelhar ? -1 : 1}) scale(${zoom})`,
        opacity: visivel * presenca,
        filter: destaque
          ? "brightness(1.45) contrast(1.12) drop-shadow(0 0 26px rgba(255,210,155,0.48))"
          : silhueta
          ? "brightness(0) drop-shadow(0 0 26px rgba(193,18,31,0.35))"
          : "grayscale(0.6) sepia(0.3) contrast(1.4) brightness(0.86) drop-shadow(0 24px 40px rgba(0,0,0,0.8))",
      }}
    >
      <Img
        src={staticFile(imagem)}
        style={{ height: "100%", width: "100%", objectFit: "contain" }}
      />
    </div>
  );
};
