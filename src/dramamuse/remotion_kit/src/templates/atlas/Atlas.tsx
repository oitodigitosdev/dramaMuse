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
import { Silhuetas } from "./Silhuetas";
import type { AtlasProps, CenaAtlas as CenaCfg, Silhueta, TipoCena } from "./types";

const fonteDoPais = (pais: string): number => {
  if (pais.length <= 8) return 142;
  if (pais.length <= 12) return 118;
  if (pais.length <= 16) return 96;
  return 78;
};

const Abertura: React.FC<{
  pais: string;
  pais_exibicao?: string;
  bandeira: AtlasProps["bandeira"];
}> = ({ pais, pais_exibicao, bandeira }) => {
  const nome = (pais_exibicao || pais).toUpperCase();
  return (
    <div
      style={{
        position: "absolute",
        left: 40,
        right: 40,
        top: "22%",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: 26,
        pointerEvents: "none",
      }}
    >
      <span
        style={{
          fontFamily: '"Arial Black", Arial, Helvetica, sans-serif',
          fontWeight: 900,
          fontSize: 38,
          letterSpacing: "10px",
          color: "#ffe2b0",
          textShadow: "0 4px 18px rgba(0,0,0,0.9)",
        }}
      >
        A LEGEND FROM
      </span>
      <span
        style={{
          fontFamily: '"Arial Black", Arial, Helvetica, sans-serif',
          fontWeight: 900,
          fontSize: fonteDoPais(nome),
          lineHeight: 1.0,
          letterSpacing: "1px",
          color: "#fff8e8",
          textAlign: "center",
          WebkitTextStroke: "9px #170407",
          paintOrder: "stroke fill",
          textShadow: "0 10px 30px rgba(0,0,0,0.85)",
        }}
      >
        {nome}
      </span>
      <div style={{ marginTop: 8, transform: "rotate(-2deg)" }}>
        <Bandeira bandeira={bandeira} largura={392} altura={252} />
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
        left: 40,
        right: 40,
        top: "17%",
        textAlign: "center",
        pointerEvents: "none",
      }}
    >
      <span
        style={{
          fontFamily: '"Arial Black", Arial, Helvetica, sans-serif',
          fontWeight: 900,
          fontSize: 66,
          lineHeight: 1.08,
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
    x: indices.length ? silhuetas[indices[0]]?.x ?? 0.5 : 0.5,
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

      {tipo === "abertura" ? (
        <Abertura
          pais={props.pais}
          pais_exibicao={props.pais_exibicao}
          bandeira={props.bandeira}
        />
      ) : null}
      {tipo === "ordem" ? <Ordem ordem={props.ordem} local_s={local_s} /> : null}
      {tipo === "fecho" ? (
        <Fecho progresso={progresso} frame={frame} dur={dur} fps={fps} />
      ) : null}
      <Atenuacao tipo={tipo} />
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
      <Legenda palavras={props.palavras} />
      <AbsoluteFill
        style={{
          pointerEvents: "none",
          background:
            "radial-gradient(ellipse at 50% 46%, rgba(0,0,0,0) 34%, rgba(0,0,0,0.24) 66%, rgba(0,0,0,0.82) 100%)",
        }}
      />
    </AbsoluteFill>
  );
};
