import React from "react";
import {
  AbsoluteFill,
  Easing,
  interpolate,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { Carimbo, COR, DISPLAY, SERIF, moldura } from "./Estilo";
import { Criatura } from "./Criatura";
import { FichaCard } from "./FichaCard";
import { Fundo } from "./Fundo";
import type { CenaFicha, FichaProps } from "./types";

type CenaProps = {
  cena: CenaFicha;
  indice: number;
  props: FichaProps;
  /** Tempo absoluto (s) do vídeo. */
  tempo: number;
};

const THIRD = 1 / 3;

const Sinais: React.FC<{ props: FichaProps; tempo: number; duracao: number }> = ({
  props,
  tempo,
  duracao,
}) => {
  const linhas = props.criatura.linhas ?? [];
  return (
    <div
      style={{
        ...moldura,
        position: "absolute",
        left: "50%",
        top: "32%",
        width: "84%",
        transform: "translateX(-50%) rotate(0.8deg)",
        padding: "28px 34px 32px",
      }}
    >
      <div
        style={{
          fontFamily: DISPLAY,
          fontWeight: 900,
          fontSize: 30,
          letterSpacing: "5px",
          color: COR.vermelho,
          marginBottom: 18,
        }}
      >
        SIGNS IT IS NEAR
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
        {linhas.map((linha, i) => {
          const atraso = 0.5 + i * Math.min(1.2, Math.max(0.7, duracao / (linhas.length + 1)));
          const aparece = interpolate(tempo, [atraso, atraso + 0.4], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
            easing: Easing.out(Easing.cubic),
          });
          return (
            <div
              key={i}
              style={{
                display: "flex",
                gap: 16,
                alignItems: "flex-start",
                opacity: aparece,
                transform: `translateY(${(1 - aparece) * 20}px)`,
              }}
            >
              <span
                style={{
                  fontFamily: DISPLAY,
                  fontWeight: 900,
                  fontSize: 30,
                  color: COR.vermelho,
                  lineHeight: 1.2,
                  flex: "0 0 auto",
                }}
              >
                {String(i + 1).padStart(2, "0")}
              </span>
              <span
                style={{
                  fontFamily: SERIF,
                  fontSize: 34,
                  lineHeight: 1.25,
                  color: COR.papel,
                  wordBreak: "break-word",
                }}
              >
                {linha}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
};

const Regra: React.FC<{ regra: string; tempo: number }> = ({ regra, tempo }) => {
  const aparece = interpolate(tempo, [0.3, 0.9], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  return (
    <div
      style={{
        position: "absolute",
        left: "50%",
        top: "44%",
        width: "84%",
        transform: `translate(-50%, -50%) scale(${0.94 + 0.06 * aparece}) rotate(-0.5deg)`,
        opacity: aparece,
        border: `4px solid ${COR.vermelho}`,
        outline: `2px solid ${COR.vermelhoEscuro}`,
        outlineOffset: 9,
        backgroundColor: "rgba(10,9,8,0.86)",
        padding: "30px 34px 34px",
        boxShadow: "0 22px 50px rgba(0,0,0,0.6)",
      }}
    >
      <div
        style={{
          fontFamily: DISPLAY,
          fontWeight: 900,
          fontSize: 30,
          letterSpacing: "6px",
          color: COR.vermelho,
          marginBottom: 16,
        }}
      >
        SURVIVAL RULE
      </div>
      <div
        style={{
          fontFamily: SERIF,
          fontWeight: 700,
          fontSize: 54,
          lineHeight: 1.16,
          color: COR.papel,
          textShadow: "2px 2px 0 rgba(0,0,0,0.6)",
          wordBreak: "break-word",
        }}
      >
        {regra}
      </div>
    </div>
  );
};

const Pergunta: React.FC<{ pergunta: string; tempo: number }> = ({ pergunta, tempo }) => {
  const aparece = interpolate(tempo, [0.25, 0.8], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });
  const pulso = 1 + Math.sin(tempo * Math.PI * 1.6) * 0.012;
  return (
    <div
      style={{
        position: "absolute",
        left: "50%",
        top: "42%",
        width: "88%",
        transform: `translate(-50%, -50%) scale(${pulso})`,
        opacity: aparece,
        textAlign: "center",
      }}
    >
      <div
        style={{
          fontFamily: SERIF,
          fontWeight: 700,
          fontSize: 92,
          lineHeight: 1.02,
          textTransform: "uppercase",
          color: COR.papel,
          textShadow: "4px 4px 0 rgba(0,0,0,0.8), 0 0 60px rgba(193,18,31,0.25)",
          wordBreak: "break-word",
        }}
      >
        {pergunta}
      </div>
      <div
        style={{
          margin: "26px auto 0",
          width: 220,
          height: 6,
          backgroundColor: COR.vermelho,
          boxShadow: "0 0 24px rgba(193,18,31,0.7)",
        }}
      />
    </div>
  );
};

export const Cena: React.FC<CenaProps> = ({ cena, indice, props, tempo }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const duracao = Math.max(0.001, cena.fim_s - cena.inicio_s);
  const progresso = Math.min(1, Math.max(0, frame / Math.max(1, duracao * fps)));
  const localTempo = tempo - cena.inicio_s;

  let conteudo: React.ReactNode = null;
  if (cena.tipo === "abertura") {
    conteudo = (
      <>
        <Criatura
          imagem={props.imagens.criatura}
          progresso={progresso}
          localFrame={frame}
          silhueta
          altura={0.66}
          x={0.58}
          baseY={1.02}
          presenca={0.9}
        />
        <Carimbo
          texto="ESCAPED"
          inicio_s={0.55}
          tempo={localTempo}
          fps={fps}
          tamanho={132}
          giro={-9}
          topo="21%"
        />
        <div
          style={{
            position: "absolute",
            left: "50%",
            top: "47%",
            width: "88%",
            transform: "translate(-50%, -50%)",
            textAlign: "center",
          }}
        >
          <div
            style={{
              fontFamily: SERIF,
              fontWeight: 700,
              fontSize: 104,
              lineHeight: 0.98,
              textTransform: "uppercase",
              color: COR.papel,
              textShadow: "5px 5px 0 rgba(0,0,0,0.75)",
              wordBreak: "break-word",
            }}
          >
            {props.titulo}
          </div>
        </div>
      </>
    );
  } else if (cena.tipo === "ficha") {
    conteudo = (
      <>
        <Criatura
          imagem={props.imagens.criatura}
          progresso={progresso}
          localFrame={frame}
          altura={0.62}
          x={0.76}
          baseY={1.12}
          presenca={0.32}
          espelhar
        />
        <FichaCard criatura={props.criatura} localFrame={frame} fps={fps} />
        <Carimbo
          texto="CLASSIFIED"
          inicio_s={0.25}
          tempo={localTempo}
          fps={fps}
          tamanho={62}
          giro={-14}
          esquerda="78%"
          topo="9%"
        />
      </>
    );
  } else if (cena.tipo === "sinais") {
    conteudo = (
      <>
        <Criatura
          imagem={props.imagens.criatura}
          progresso={progresso}
          localFrame={frame}
          altura={0.72}
          x={0.7}
          baseY={1.1}
          presenca={0.55}
        />
        <Sinais props={props} tempo={localTempo} duracao={duracao} />
      </>
    );
  } else if (cena.tipo === "regra") {
    conteudo = (
      <>
        <Criatura
          imagem={props.imagens.criatura}
          progresso={progresso}
          localFrame={frame}
          silhueta
          altura={0.5}
          x={0.5}
          baseY={1.06}
          presenca={0.35}
        />
        <Regra regra={props.regra} tempo={localTempo} />
        <Carimbo
          texto="RULE #1"
          inicio_s={0.2}
          tempo={localTempo}
          fps={fps}
          tamanho={70}
          giro={8}
          esquerda="26%"
          topo="12%"
        />
      </>
    );
  } else {
    conteudo = (
      <>
        <Criatura
          imagem={props.imagens.criatura}
          progresso={progresso}
          localFrame={frame}
          silhueta
          altura={0.8}
          x={0.5}
          baseY={1.24}
          presenca={0.7}
        />
        <Pergunta pergunta={props.pergunta} tempo={localTempo} />
        <Carimbo
          texto="YOUR CHOICE"
          inicio_s={0.5}
          tempo={localTempo}
          fps={fps}
          tamanho={58}
          giro={-7}
          esquerda="50%"
          topo="68%"
        />
      </>
    );
  }

  return (
    <AbsoluteFill style={{ backgroundColor: COR.preto }}>
      <Fundo imagem={props.imagens.fundo} progresso={progresso} variacao={indice} />
      {conteudo}
      <div
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          bottom: 18,
          textAlign: "center",
          fontFamily: DISPLAY,
          fontWeight: 900,
          fontSize: 18,
          letterSpacing: "8px",
          color: "rgba(239,230,210,0.32)",
        }}
      >
        {String(indice + 1).padStart(2, "0")} / {String(props.cenas.length).padStart(2, "0")}
      </div>
      <div
        style={{
          position: "absolute",
          left: 0,
          top: `${THIRD * 100}%`,
          width: 6,
          height: 46,
          backgroundColor: COR.vermelho,
          opacity: 0.8,
        }}
      />
    </AbsoluteFill>
  );
};
