import React from "react";
import { AbsoluteFill, Easing, Img, interpolate, staticFile } from "remotion";
import { CHAO_Y } from "./Ceu";
import type { Silhueta } from "./types";

const H = 1920;
// O zoom maximo da camera e 1,26 e o pan fica dentro da margem segura.
export function posicao(indice: number, indices: number[], silhuetas: Silhueta[]) {
  const ordem = [...indices].sort((a, b) => silhuetas[a].x - silhuetas[b].x);
  const coluna = 0.76 / ordem.length;
  return {
    x: 0.12 + (ordem.indexOf(indice) + 0.5) * coluna,
    largura: coluna * 0.94,
  };
}

const hash = (texto: string): number =>
  Array.from(texto).reduce((acc, c) => (Math.imul(acc, 31) + c.charCodeAt(0)) >>> 0, 7);

type Props = {
  /** Silhuetas visiveis nesta cena. */
  indices: number[];
  silhuetas: Silhueta[];
  /** Progresso local da cena (0..1), para a entrada escalonada. */
  progresso: number;
};

/**
 * Figuras pretas recortadas contra o ceu (contraluz), sem sombra. A entrada
 * sobe de tras da linha do chao (ancorada) e a figura nunca some enquanto a
 * cena existe. Espelhamento e inclinacao deterministicos evitam que duas
 * figuras parecidas fiquem identicas no quadro.
 */
export const Silhuetas: React.FC<Props> = ({ indices, silhuetas, progresso }) => {
  const p = Math.min(1, Math.max(0, progresso));
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {indices.map((indice, ordem) => {
        const silhueta = silhuetas[indice];
        if (!silhueta) return null;
        const { x, largura } = posicao(indice, indices, silhuetas);
        const atraso = ordem * 0.06;
        const entrada = interpolate(p, [atraso, atraso + 0.18], [0, 1], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
          easing: Easing.out(Easing.cubic),
        });
        const alturaPx = Math.max(80, silhueta.altura * H);
        const h = hash(`${silhueta.imagem}-${indice}`);
        const espelho = h % 2 === 1 ? -1 : 1;
        const inclinacao = (((h >> 1) % 3) - 1) * 1.1;
        const topo = CHAO_Y - alturaPx + 8;
        return (
          <div
            key={`${silhueta.imagem}-${indice}`}
            style={{
              position: "absolute",
              left: `${x * 100}%`,
              top: topo,
              width: `${largura * 100}%`,
              height: alturaPx,
              overflow: "hidden",
              transform: "translateX(-50%)",
            }}
          >
            <Img
              src={staticFile(silhueta.imagem)}
              style={{
                width: "100%",
                height: "100%",
                objectFit: "contain",
                objectPosition: "50% 100%",
                filter: "brightness(0)",
                transformOrigin: "50% 100%",
                transform: `translateY(${(1 - entrada) * 100}%) scaleX(${espelho}) rotate(${inclinacao * entrada}deg)`,
              }}
            />
          </div>
        );
      })}
    </AbsoluteFill>
  );
};
