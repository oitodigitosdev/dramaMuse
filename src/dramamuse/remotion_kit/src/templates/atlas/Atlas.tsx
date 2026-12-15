import React from "react";
import {
  AbsoluteFill,
  Audio,
  Easing,
  interpolate,
  Sequence,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { Atenuacao } from "./Atmosfera";
import { Bandeira } from "./Bandeira";
import { Camera } from "./Camera";
import { Ceu } from "./Ceu";
import { intervalosDasCenas } from "./frames.mjs";
import { Legenda } from "./Legenda";
import { Ordem } from "./Ordem";
import { Particulas } from "./Particulas";
import { posicao, Silhuetas } from "./Silhuetas";
import type { AtlasProps, CenaAtlas as CenaCfg, Silhueta, TipoCena } from "./types";

/** Margem segura comum: nada de texto encostando na borda do 9:16. */
const MARGEM = 64;

const fonteDoPais = (pais: string): number => {
  if (pais.length <= 8) return 142;
  if (pais.length <= 12) return 118;
  if (pais.length <= 16) return 96;
  return 80;
};

const Abertura: React.FC<{
  pais: string;
  pais_exibicao?: string;
  bandeira: AtlasProps["bandeira"];
  sinal: string;
  ordem: string;
}> = ({ pais, pais_exibicao, bandeira, sinal, ordem }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  // Assenta sem sumir: a abertura inteira ja esta legivel no frame zero.
  const assenta = interpolate(frame / fps, [0, 0.55], [1.05, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const nome = (pais_exibicao || pais).toUpperCase();
  return (
    <div
      style={{
        position: "absolute",
        left: MARGEM,
        right: MARGEM,
        top: 0,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        paddingTop: 168,
        pointerEvents: "none",
      }}
    >
      <span
        style={{
          fontFamily: '"Arial Black", Arial, Helvetica, sans-serif',
          fontWeight: 900,
          fontSize: 40,
          letterSpacing: "12px",
          color: "#ffe2b0",
          textShadow: "0 4px 18px rgba(0,0,0,0.95)",
        }}
      >
        A LEGEND FROM
      </span>
      <div
        style={{
          width: 108,
          height: 4,
          margin: "22px 0 26px",
          backgroundColor: "#c8331a",
          boxShadow: "0 0 18px rgba(200,51,26,0.7)",
        }}
      />
      <span
        style={{
          fontFamily: '"Arial Black", Arial, Helvetica, sans-serif',
          fontWeight: 900,
          fontSize: fonteDoPais(nome),
          lineHeight: 0.98,
          letterSpacing: "1px",
          color: "#fff8e8",
          textAlign: "center",
          maxWidth: "100%",
          wordBreak: "break-word",
          WebkitTextStroke: "9px #170407",
          paintOrder: "stroke fill",
          textShadow: "0 10px 30px rgba(0,0,0,0.85)",
          transform: `scale(${assenta})`,
        }}
      >
        {nome}
      </span>
      {/* A ameaca entra junto com o nome: o espectador sabe o que o espera. */}
      <span
        style={{
          marginTop: 30,
          maxWidth: "94%",
          fontFamily: 'Georgia, "Times New Roman", serif',
          fontStyle: "italic",
          fontWeight: 700,
          fontSize: 46,
          lineHeight: 1.22,
          letterSpacing: "0.5px",
          textAlign: "center",
          color: "#ffe6c4",
          textShadow: "0 6px 22px rgba(0,0,0,0.95), 0 2px 4px rgba(0,0,0,0.9)",
        }}
      >
        “{sinal}”
      </span>
      <div
        style={{
          marginTop: 26,
          padding: "14px 24px",
          borderTop: "2px solid rgba(255,90,60,0.7)",
          borderBottom: "2px solid rgba(255,90,60,0.7)",
          fontFamily: '"Arial Black", Arial, Helvetica, sans-serif',
          fontWeight: 900,
          fontSize: 38,
          lineHeight: 1.12,
          letterSpacing: "4px",
          textAlign: "center",
          color: "#ff5a3c",
          textShadow: "0 0 26px rgba(255,60,30,0.55), 0 6px 18px rgba(0,0,0,0.9)",
        }}
      >
        {ordem}
      </div>
      <div style={{ marginTop: 42, transform: "rotate(-2deg)" }}>
        <Bandeira pais={pais} bandeira={bandeira} largura={340} altura={170} />
      </div>
    </div>
  );
};

const Sinal: React.FC<{ sinal: string; centro: { x: number; y: number }; local_s: number }> = ({
  sinal,
  centro,
  local_s,
}) => (
  <>
    <div
      style={{
        position: "absolute",
        left: MARGEM,
        right: MARGEM,
        top: 158,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        pointerEvents: "none",
      }}
    >
      <span
        style={{
          fontFamily: '"Arial Black", Arial, Helvetica, sans-serif',
          fontWeight: 900,
          fontSize: 32,
          letterSpacing: "12px",
          color: "#ffcf8a",
          textShadow: "0 4px 16px rgba(0,0,0,0.95)",
        }}
      >
        THE SIGN
      </span>
      <div
        style={{
          width: 92,
          height: 4,
          margin: "18px 0 24px",
          backgroundColor: "#c8331a",
          boxShadow: "0 0 16px rgba(200,51,26,0.65)",
        }}
      />
      <span
        style={{
          fontFamily: '"Arial Black", Arial, Helvetica, sans-serif',
          fontWeight: 900,
          fontSize: 64,
          lineHeight: 1.08,
          maxWidth: "100%",
          textAlign: "center",
          color: "#ffe9c8",
          WebkitTextStroke: "7px #1a0508",
          paintOrder: "stroke fill",
          textShadow: "0 8px 26px rgba(0,0,0,0.9)",
        }}
      >
        {sinal.toUpperCase()}
      </span>
    </div>
    <svg
      width={1080}
      height={1920}
      viewBox="0 0 1080 1920"
      style={{ position: "absolute", inset: 0, pointerEvents: "none" }}
    >
      {[0, 1, 2].map((i) => {
        const fase = (local_s * 0.9 + i / 3) % 1;
        return (
          <circle
            key={i}
            cx={centro.x * 1080}
            cy={centro.y * 1920}
            r={70 + fase * 430}
            fill="none"
            stroke="#ffcf8a"
            strokeWidth={6 - fase * 4}
            opacity={(1 - fase) * 0.5}
          />
        );
      })}
    </svg>
  </>
);

const Fecho: React.FC<{ progresso: number; frame: number; dur: number; fps: number }> = ({
  progresso,
  frame,
  dur,
  fps,
}) => {
  const escuro = interpolate(progresso, [0.35, 1], [0, 0.88], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.in(Easing.cubic),
  });
  const resta = Math.max(0, dur - frame);
  const flash = resta < 0.5 * fps ? resta / (0.5 * fps) : 0;
  return (
    <>
      <AbsoluteFill style={{ backgroundColor: "#000000", opacity: escuro }} />
      <AbsoluteFill style={{ backgroundColor: "#c8331a", opacity: 0.18 * flash }} />
    </>
  );
};

const CenaAtlas: React.FC<{
  cena: CenaCfg;
  dur: number;
  silhuetas: Silhueta[];
  props: AtlasProps;
}> = ({ cena, dur, silhuetas, props }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const progresso = Math.min(1, frame / Math.max(1, dur - 1));
  const local_s = frame / fps;
  const tipo: TipoCena = cena.tipo;
  const indices = cena.silhuetas ?? [];
  const centro = {
    x: indices.length ? posicao(indices[0], indices, silhuetas).x : 0.5,
    y: 0.6,
  };

  return (
    <AbsoluteFill>
      <Camera tipo={tipo} progresso={progresso} frame={frame}>
        <Ceu tipo={tipo} progresso={progresso} semente={`${props.pais}-${tipo}`} />
        <Silhuetas indices={indices} silhuetas={silhuetas} progresso={progresso} />
        <Particulas semente={`${props.pais}-${tipo}-${cena.inicio_s}`} />
        {tipo === "sinal" ? <Sinal sinal={props.sinal} centro={centro} local_s={local_s} /> : null}
      </Camera>

      {tipo === "abertura" && local_s < 4.5 ? (
        <Abertura
          pais={props.pais}
          pais_exibicao={props.pais_exibicao}
          bandeira={props.bandeira}
          sinal={props.sinal}
          ordem={props.ordem}
        />
      ) : null}
      {tipo === "ordem" ? <Ordem ordem={props.ordem} local_s={local_s} /> : null}
      {tipo === "fecho" ? (
        <Fecho progresso={progresso} frame={frame} dur={dur} fps={fps} />
      ) : null}
      <Atenuacao tipo={tipo} />
      {/* Corte respirado: a cena nova sobe do preto; a abertura nunca escurece. */}
      {tipo !== "abertura" ? (
        <AbsoluteFill
          style={{
            backgroundColor: "#000000",
            opacity:
              0.62 *
              (1 -
                interpolate(frame, [0, 4], [0, 1], {
                  extrapolateLeft: "clamp",
                  extrapolateRight: "clamp",
                  easing: Easing.out(Easing.quad),
                })),
          }}
        />
      ) : null}
    </AbsoluteFill>
  );
};

export const Atlas: React.FC<AtlasProps> = (props) => {
  const { fps, durationInFrames } = useVideoConfig();
  const cenas = props.cenas ?? [];
  const silhuetas = props.silhuetas ?? [];
  const intervalos = intervalosDasCenas(cenas, fps, durationInFrames);

  return (
    <AbsoluteFill style={{ backgroundColor: "#080204" }}>
      {props.narracao_mp3 ? <Audio src={staticFile(props.narracao_mp3)} /> : null}
      {cenas.map((cena, i) => {
        const { inicio, duracao } = intervalos[i];
        if (duracao <= 0) return null;
        return (
          <Sequence key={`${cena.tipo}-${i}`} from={inicio} durationInFrames={duracao} name={`${cena.tipo}-${i}`}>
            <CenaAtlas cena={cena} dur={duracao} silhuetas={silhuetas} props={props} />
          </Sequence>
        );
      })}
      {/* Escurecimento de leitura fica sob a legenda, para nao apagar o texto. */}
      <AbsoluteFill
        style={{
          pointerEvents: "none",
          background:
            "radial-gradient(ellipse at 50% 46%, rgba(0,0,0,0) 36%, rgba(0,0,0,0.22) 68%, rgba(0,0,0,0.72) 100%)",
        }}
      />
      <AbsoluteFill
        style={{
          pointerEvents: "none",
          background:
            "linear-gradient(180deg, rgba(0,0,0,0) 62%, rgba(0,0,0,0.22) 74%, rgba(0,0,0,0.62) 100%)",
        }}
      />
      <Legenda palavras={props.palavras} />
    </AbsoluteFill>
  );
};
