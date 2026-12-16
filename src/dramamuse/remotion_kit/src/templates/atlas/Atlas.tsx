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
import { Ceu, paletaDoAto } from "./Ceu";
import { Cenario } from "./Cenario";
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

const fonteDoSinal = (texto: string): number => {
  const n = texto.length;
  if (n <= 18) return 64;
  if (n <= 34) return 54;
  if (n <= 56) return 46;
  return 40;
};

/** Teaser curto do sinal: a abertura nao antecipa o texto inteiro do desfecho. */
const resumirSinal = (sinal: string): string => {
  const palavras = sinal.trim().split(/\s+/).filter(Boolean);
  if (palavras.length <= 4 && sinal.length <= 34) return sinal;
  const trecho = palavras.slice(0, 5);
  while (trecho.length > 1 &&
    (trecho.join(" ").length > 31 || /^(in|of|with|at|a|an|the|and|to|on|from)$/i.test(trecho[trecho.length - 1]))) {
    trecho.pop();
  }
  return trecho.join(" ") + "…";
};

const Abertura: React.FC<{
  pais: string;
  pais_exibicao?: string;
  bandeira: AtlasProps["bandeira"];
  sinal: string;
}> = ({ pais, pais_exibicao, bandeira, sinal }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  // Assenta sem sumir: a abertura inteira ja esta legivel no frame zero.
  const assenta = interpolate(frame / fps, [0, 0.55], [1.05, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const nome = (pais_exibicao || pais).toUpperCase();
  const teaser = resumirSinal(sinal);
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
      {/* So um vislumbre do sinal; a ordem completa fica para o fecho. */}
      <span
        style={{
          marginTop: 28,
          maxWidth: "88%",
          fontFamily: 'Georgia, "Times New Roman", serif',
          fontStyle: "italic",
          fontWeight: 700,
          fontSize: 42,
          lineHeight: 1.22,
          letterSpacing: "0.5px",
          textAlign: "center",
          color: "#ffe6c4",
          textShadow: "0 6px 22px rgba(0,0,0,0.95), 0 2px 4px rgba(0,0,0,0.9)",
        }}
      >
        “{teaser}”
      </span>
      <div style={{ marginTop: 40, transform: "rotate(-2deg)" }}>
        <Bandeira pais={pais} bandeira={bandeira} largura={340} altura={170} />
      </div>
    </div>
  );
};

const Sinal: React.FC<{ sinal: string; centro: { x: number; y: number }; local_s: number }> = ({
  sinal,
  centro,
  local_s,
}) => {
  const texto = sinal.toUpperCase();
  const fonte = fonteDoSinal(texto);
  return (
    <>
      <div
        style={{
          position: "absolute",
          left: MARGEM,
          right: MARGEM,
          top: 150,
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
            margin: "16px 0 20px",
            backgroundColor: "#c8331a",
            boxShadow: "0 0 16px rgba(200,51,26,0.65)",
          }}
        />
        <span
          style={{
            fontFamily: '"Arial Black", Arial, Helvetica, sans-serif',
            fontWeight: 900,
            fontSize: fonte,
            lineHeight: 1.08,
            maxWidth: "100%",
            textAlign: "center",
            color: "#ffe9c8",
            WebkitTextStroke: "7px #1a0508",
            paintOrder: "stroke fill",
            textShadow: "0 8px 26px rgba(0,0,0,0.9)",
          }}
        >
          {texto}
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
};

/** Fecho: o contraluz permanece ate a ultima palavra; so um veu quente final. */
const Fecho: React.FC<{ progresso: number; frame: number; dur: number; fps: number }> = ({
  progresso,
  frame,
  dur,
  fps,
}) => {
  const resta = Math.max(0, dur - frame);
  const flash = resta < 0.5 * fps ? resta / (0.5 * fps) : 0;
  const calor = interpolate(progresso, [0.1, 1], [0.05, 0.16], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  return (
    <>
      {/* Brasa quente no horizonte, nunca um preto que apaga a cena narrada. */}
      <AbsoluteFill
        style={{
          pointerEvents: "none",
          background: `radial-gradient(ellipse at 50% 62%, rgba(255,140,70,${calor}) 0%, rgba(200,60,25,${calor * 0.5}) 34%, rgba(0,0,0,0) 68%)`,
        }}
      />
      <AbsoluteFill style={{ backgroundColor: "#c8331a", opacity: 0.16 * flash }} />
    </>
  );
};

const CenaAtlas: React.FC<{
  cena: CenaCfg;
  dur: number;
  silhuetas: Silhueta[];
  props: AtlasProps;
  indice: number;
  total: number;
  ato: number;
  entradaFrames: number;
}> = ({ cena, dur, silhuetas, props, indice, total, ato, entradaFrames }) => {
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
  const paleta = paletaDoAto(ato);
  const uid = `${indice}-${tipo}`;
  // Crossfade organico sobre a cena anterior: a cena nova surge sem corte seco.
  const opacidade =
    indice === 0
      ? 1
      : interpolate(frame, [0, entradaFrames], [0, 1], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
          easing: Easing.out(Easing.quad),
        });

  return (
    <AbsoluteFill style={{ opacity: opacidade }}>
      <Camera tipo={tipo} progresso={progresso} frame={frame} indice={indice}>
        <Ceu
          tipo={tipo}
          progresso={progresso}
          semente={`${props.pais}-${tipo}-${indice}`}
          ato={ato}
          uid={uid}
        />
        <Cenario
          paleta={paleta}
          progresso={progresso}
          semente={`${props.pais}-${tipo}-${indice}-${total}`}
        />
        <Silhuetas indices={indices} silhuetas={silhuetas} progresso={progresso} />
        <Particulas semente={`${props.pais}-${tipo}-${cena.inicio_s}`} />
      </Camera>
      {tipo === "sinal" ? <Sinal sinal={props.sinal} centro={centro} local_s={local_s} /> : null}

      {tipo === "abertura" && local_s < 4.8 ? (
        <div
          style={{
            position: "absolute",
            inset: 0,
            pointerEvents: "none",
            opacity:
              1 -
              interpolate(local_s, [4.2, 4.8], [0, 1], {
                extrapolateLeft: "clamp",
                extrapolateRight: "clamp",
              }),
          }}
        >
          <Abertura
            pais={props.pais}
            pais_exibicao={props.pais_exibicao}
            bandeira={props.bandeira}
            sinal={props.sinal}
          />
        </div>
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
  // Sobra das cenas anteriores durante o crossfade; a ultima termina no total.
  const entradaFrames = Math.max(1, Math.round(0.3 * fps));
  const duracaoTotal = Math.max(
    1,
    props.duracao_s && props.duracao_s > 0 ? props.duracao_s : durationInFrames / fps,
  );

  return (
    <AbsoluteFill style={{ backgroundColor: "#080204" }}>
      {props.narracao_mp3 ? <Audio src={staticFile(props.narracao_mp3)} /> : null}
      {cenas.map((cena, i) => {
        const { inicio, duracao } = intervalos[i];
        if (duracao <= 0) return null;
        const overlap = i < cenas.length - 1 ? entradaFrames : 0;
        const ato = Math.min(1, Math.max(0, cena.inicio_s / duracaoTotal));
        return (
          <Sequence
            key={`${cena.tipo}-${i}`}
            from={inicio}
            durationInFrames={duracao + overlap}
            name={`${cena.tipo}-${i}`}
          >
            <CenaAtlas
              cena={cena}
              dur={duracao}
              silhuetas={silhuetas}
              props={props}
              indice={i}
              total={cenas.length}
              ato={ato}
              entradaFrames={entradaFrames}
            />
          </Sequence>
        );
      })}
      {/* Escurecimento de leitura fica sob a legenda, para nao apagar o texto. */}
      <AbsoluteFill
        style={{
          pointerEvents: "none",
          background:
            "radial-gradient(ellipse at 50% 46%, rgba(0,0,0,0) 36%, rgba(0,0,0,0.2) 68%, rgba(0,0,0,0.6) 100%)",
        }}
      />
      <AbsoluteFill
        style={{
          pointerEvents: "none",
          background:
            "linear-gradient(180deg, rgba(0,0,0,0) 62%, rgba(0,0,0,0.2) 74%, rgba(0,0,0,0.58) 100%)",
        }}
      />
      <Legenda palavras={props.palavras} />
    </AbsoluteFill>
  );
};
