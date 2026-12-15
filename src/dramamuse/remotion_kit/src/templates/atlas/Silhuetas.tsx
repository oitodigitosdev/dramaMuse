import React from "react";
import { AbsoluteFill, Easing, Img, interpolate, staticFile } from "remotion";
import { CHAO_Y } from "./Ceu";
import type { Silhueta } from "./types";

const H = 1920;
// O zoom máximo da câmera é 1,22 e o pan chega a 25 px.
export function posicao(indice: number, indices: number[], silhuetas: Silhueta[]) {
  const ordem = [...indices].sort((a, b) => silhuetas[a].x - silhuetas[b].x);
  const coluna = 0.76 / ordem.length;
  return {
    x: 0.12 + (ordem.indexOf(indice) + 0.5) * coluna,
    largura: coluna * 0.94,
  };
}

type Props = {
  /** Silhuetas visiveis nesta cena. */
  indices: number[];
  silhuetas: Silhueta[];
  /** Progresso local da cena (0..1), para a entrada escalonada. */
  progresso: number;
};

/**
 * Figuras pretas recortadas contra o ceu (contraluz). O `brightness(0)` garante
 * silhueta solida mesmo se o PNG vier com algum resto de cor.
 */
export const Silhuetas: React.FC<Props> = ({ indices, silhuetas, progresso }) => {
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {indices.map((indice, ordem) => {
        const silhueta = silhuetas[indice];
        if (!silhueta) return null;
        const { x, largura } = posicao(indice, indices, silhuetas);
        const atraso = ordem * 0.08;
        const entrada = interpolate(progresso, [atraso, atraso + 0.22], [0, 1], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
          easing: Easing.out(Easing.cubic),
        });
        const alturaPx = Math.max(80, silhueta.altura * H);
        return (
          <div
            key={`${silhueta.imagem}-${indice}`}
            style={{
              position: "absolute",
              left: `${x * 100}%`,
              top: CHAO_Y,
              width: `${largura * 100}%`,
              height: alturaPx,
              transform: `translate(-50%, -100%) translateY(${(1 - entrada) * 26}px) scale(${0.94 + 0.06 * entrada})`,
              opacity: entrada,
            }}
          >
            <Img
              src={staticFile(silhueta.imagem)}
              style={{
                width: "100%",
                height: "100%",
                objectFit: "contain",
                objectPosition: "50% 100%",
                filter: "brightness(0) drop-shadow(0 0 14px rgba(0,0,0,0.55))",
              }}
            />
          </div>
        );
      })}
    </AbsoluteFill>
  );
};
