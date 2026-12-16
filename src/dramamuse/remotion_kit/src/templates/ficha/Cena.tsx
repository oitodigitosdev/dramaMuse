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
import { BarraAmeaca, FichaCard } from "./FichaCard";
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
/** Margem segura do 9:16: texto nunca encosta na borda. */
const MARGEM = 64;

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
        top: "14%",
        width: "86%",
        transform: "translateX(-50%) rotate(0.8deg)",
        padding: "30px 36px 34px",
        backgroundColor: "rgba(8,7,6,0.9)",
      }}
    >
      <div
        style={{
          fontFamily: DISPLAY,
          fontWeight: 900,
          fontSize: 30,
          letterSpacing: "6px",
          color: COR.vermelho,
          paddingBottom: 14,
          marginBottom: 20,
          borderBottom: `2px solid rgba(239,230,210,0.28)`,
          textShadow: "0 2px 10px rgba(0,0,0,0.9)",
        }}
      >
        SIGNS IT IS NEAR
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
        {linhas.map((linha, i) => {
          const atraso = 0.35 + i * Math.min(4, duracao / Math.max(1, linhas.length));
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
                  fontSize: 46,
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
        top: "29%",
        width: "86%",
        transform: `translate(-50%, -50%) scale(${0.94 + 0.06 * aparece}) rotate(-0.5deg)`,
        opacity: aparece,
        border: `4px solid ${COR.vermelho}`,
        outline: `2px solid ${COR.vermelhoEscuro}`,
        outlineOffset: 9,
        backgroundColor: "rgba(8,7,6,0.92)",
        padding: "32px 36px 36px",
        boxShadow: "0 22px 50px rgba(0,0,0,0.7)",
      }}
    >
      <div
        style={{
          fontFamily: DISPLAY,
          fontWeight: 900,
          fontSize: 30,
          letterSpacing: "6px",
          color: COR.vermelho,
          marginBottom: 18,
        }}
      >
        SURVIVAL RULE
      </div>
      <div
        style={{
          fontFamily: SERIF,
          fontWeight: 700,
          fontSize: 56,
          lineHeight: 1.16,
          color: COR.papel,
          textShadow: "2px 2px 0 rgba(0,0,0,0.7)",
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
        top: "22%",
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
        {/* A criatura fica guardada: a abertura mostra so o cenario e o aviso. */}
        {/* Kicker fixo: hierarquia ja montada no frame zero. */}
        <div
          style={{
            position: "absolute",
            left: MARGEM,
            right: MARGEM,
            top: 148,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 16,
          }}
        >
          <span
            style={{
              fontFamily: DISPLAY,
              fontWeight: 900,
              fontSize: 36,
              letterSpacing: "12px",
              color: COR.vermelho,
              textShadow: "0 2px 12px rgba(0,0,0,0.9)",
            }}
          >
            MONSTER FILE
          </span>
          <div
            style={{
              width: 120,
              height: 3,
              backgroundColor: COR.vermelho,
              boxShadow: "0 0 18px rgba(193,18,31,0.7)",
            }}
          />
        </div>
        <Carimbo
          texto="WARNING"
          inicio_s={Math.min(3, duracao * 0.3)}
          tempo={localTempo}
          fps={fps}
          tamanho={94}
          giro={-9}
          topo="67%"
        />
        <div
          style={{
            position: "absolute",
            left: MARGEM,
            right: MARGEM,
            top: "25%",
            transform: "translateY(-50%)",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            textAlign: "center",
          }}
        >
          <div
            style={{
              fontFamily: SERIF,
              fontWeight: 700,
              fontSize: 100,
              lineHeight: 0.96,
              textTransform: "uppercase",
              color: COR.papel,
              textShadow: "5px 5px 0 rgba(0,0,0,0.75), 0 0 60px rgba(0,0,0,0.6)",
              wordBreak: "break-word",
            }}
          >
            {props.criatura.origem}
          </div>
          {/* A ameaca ja vem cheia: o gancho aparece no primeiro quadro. */}
          <div
            style={{
              marginTop: 36,
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              gap: 12,
            }}
          >
            <span
              style={{
                fontFamily: DISPLAY,
                fontWeight: 900,
                fontSize: 24,
                letterSpacing: "8px",
                color: COR.vermelho,
                textShadow: "0 2px 10px rgba(0,0,0,0.9)",
              }}
            >
              THREAT LEVEL
            </span>
            <BarraAmeaca nivel={props.criatura.ameaca} progresso={Math.min(1, localTempo / 1.4)} />
          </div>
        </div>
      </>
    );
  } else if (cena.tipo === "ficha") {
    conteudo = (
      <>
        {/* Sem criatura na ficha: os indícios ainda estao por vir. */}
        <FichaCard criatura={props.criatura} localFrame={frame} fps={fps} />
        <Carimbo
          texto="CLASSIFIED"
          inicio_s={0.25}
          tempo={localTempo}
          fps={fps}
          tamanho={62}
          giro={-14}
          esquerda="72%"
          topo="7%"
        />
      </>
    );
  } else if (cena.tipo === "sinais") {
    conteudo = (
      <>
        {/* Os sinais preparam a chegada; a criatura so aparece depois deles. */}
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
          destaque
          espelhar
          altura={0.39}
          baseY={0.76}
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
    const quantidade = props.pergunta.trim().split(/\s+/).length;
    const primeira = props.palavras[props.palavras.length - quantidade]?.inicio_s ?? cena.inicio_s;
    const entrada = Math.max(cena.inicio_s, Math.min(primeira - 0.35, cena.fim_s - 2.6));
    const perguntaTempo = tempo - entrada;
    const aproximacao = Math.min(1, localTempo / Math.max(1, entrada - cena.inicio_s));
    conteudo = (
      <>
        <Criatura
          imagem={props.imagens.criatura}
          progresso={progresso}
          localFrame={frame}
          destaque
          altura={perguntaTempo < 0 ? 0.48 + aproximacao * 0.12 : 0.43}
          baseY={0.74}
        />
        {perguntaTempo >= 0 && (
          <>
            <Pergunta pergunta={props.pergunta} tempo={perguntaTempo} />
            <Carimbo
              texto="YOUR CHOICE"
              inicio_s={0.5}
              tempo={perguntaTempo}
              fps={fps}
              tamanho={58}
              giro={-7}
              esquerda="50%"
              topo="68%"
            />
          </>
        )}
      </>
    );
  }

  const fundos = props.imagens.fundos ?? [];
  const fundo =
    cena.fundo ?? fundos[indice % Math.max(1, fundos.length)] ?? props.imagens.fundo;

  // Muda para um detalhe do mesmo cenário na pausa mais próxima do meio.
  const meio = (cena.inicio_s + cena.fim_s) / 2;
  const corte = props.palavras
    .filter((p) => Math.abs(p.inicio_s - meio) < duracao * 0.15)
    .reduce((melhor, p) => Math.abs(p.inicio_s - meio) < Math.abs(melhor - meio)
      ? p.inicio_s : melhor, cena.fim_s);
  const detalhe = duracao >= 8 && tempo >= corte;

  return (
    <AbsoluteFill style={{ backgroundColor: COR.preto }}>
      <AbsoluteFill style={{transform: detalhe ? "scale(1.28)" : "none"}}>
        <Fundo imagem={fundo} progresso={progresso} variacao={indice} />
      </AbsoluteFill>
      {conteudo}
      <div
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          bottom: 30,
          textAlign: "center",
          fontFamily: DISPLAY,
          fontWeight: 900,
          fontSize: 18,
          letterSpacing: "8px",
          color: "rgba(239,230,210,0.4)",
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
