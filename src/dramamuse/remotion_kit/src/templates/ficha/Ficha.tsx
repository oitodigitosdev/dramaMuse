import React from "react";
import {
  AbsoluteFill,
  Audio,
  Sequence,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { Cena } from "./Cena";
import { Grao, Vinheta } from "./Estilo";
import { Legenda } from "./Legenda";
import { quadroNoLimite } from "./tempo";
import type { FichaProps } from "./types";

/** Template T3 "ficha": narrativa de monster file em 9:16, 30 fps. */
export const Ficha: React.FC<FichaProps> = (props) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const tempo = frame / fps;

  // Respiro preto de 1 frame na virada de cena: o corte parece impresso.
  // A abertura fica de fora para o frame zero nunca escurecer o gancho.
  const brilhoCorte = props.cenas.reduce((acc, cena) => {
    if (cena.inicio_s <= 0) return acc;
    const local = Math.abs(tempo - cena.inicio_s) * fps;
    return Math.min(acc, interpolate(local, [0, 2], [0.35, 1], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    }));
  }, 1);

  return (
    <AbsoluteFill style={{ backgroundColor: "#000000" }}>
      {props.narracao_mp3 ? <Audio src={staticFile(props.narracao_mp3)} /> : null}

      {props.cenas.map((cena, i) => {
        const from = quadroNoLimite(cena.inicio_s, fps);
        const fim = quadroNoLimite(cena.fim_s, fps);
        const duracao = fim - from;
        if (duracao <= 0) return null;
        return (
          <Sequence
            key={`${cena.tipo}-${i}`}
            from={from}
            durationInFrames={duracao}
            name={`${cena.tipo}-${i}`}
          >
            <Cena cena={cena} indice={i} props={props} tempo={tempo} />
          </Sequence>
        );
      })}

      {/* O respiro de corte agora cobre a imagem inteira, nao so os graos. */}
      <AbsoluteFill
        style={{
          backgroundColor: "#000000",
          opacity: Math.max(0, 0.55 * (1 - brilhoCorte)),
        }}
      />

      {/* Escurecimento do rodape para a legenda sempre vencer o fundo. */}
      <AbsoluteFill
        style={{
          pointerEvents: "none",
          background:
            "linear-gradient(180deg, rgba(0,0,0,0) 58%, rgba(0,0,0,0.18) 72%, rgba(0,0,0,0.66) 100%)",
        }}
      />

      <AbsoluteFill style={{ opacity: brilhoCorte }}>
        <Grao />
        <Vinheta />
        <Legenda palavras={props.palavras ?? []} tempo={tempo} fps={fps} />
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
