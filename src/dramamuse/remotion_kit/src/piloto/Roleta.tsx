import React from "react";
import {
  AbsoluteFill,
  Easing,
  Img,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import type { RoletaCfg } from "./types";

const W = 1080;
const H = 1920;
const CX = W / 2;
const CY = 820;
const RAIO = 286;
const VOLTAS = 4;
const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

const ponto = (angulo: number, raio: number) => {
  const rad = (angulo * Math.PI) / 180;
  return { x: CX + raio * Math.sin(rad), y: CY - raio * Math.cos(rad) };
};

const easeOut = Easing.out(Easing.cubic);

export const Roleta: React.FC<{ roleta: RoletaCfg }> = ({ roleta }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  const total = Math.max(2, roleta.criaturas.length);
  const indice = Math.min(total - 1, Math.max(0, roleta.indice));
  const base = (indice / total) * 360;
  const alvo = VOLTAS * 360 + ((360 - base) % 360 + 360) % 360;
  const inicioGiro = 0.3;
  const fimGiro = Math.max(inicioGiro + 0.5, roleta.revelar_em);
  const giro = interpolate(t, [inicioGiro, fimGiro], [0, alvo], {
    ...clamp,
    easing: easeOut,
  });

  const saida = interpolate(t, [roleta.fim - 0.35, roleta.fim], [1, 0], clamp);
  const revelou = t >= roleta.revelar_em;
  const desdeRevelou = Math.max(0, t - roleta.revelar_em);

  const flash = interpolate(desdeRevelou, [0, 0.05, 0.22], [1, 0.75, 0], clamp);
  const apagaRoleta = interpolate(desdeRevelou, [0, 0.14], [1, 0], clamp);
  const cartao = interpolate(desdeRevelou, [0.04, 0.26], [0, 1], {
    ...clamp,
    easing: easeOut,
  });
  const escalaCartao = interpolate(desdeRevelou, [0.04, 0.3], [0.82, 1], {
    ...clamp,
    easing: Easing.out(Easing.back(1.35)),
  });

  const titulo = roleta.pergunta.toUpperCase();
  const fadeTitulo = interpolate(t, [0, 0.4], [0.85, 1], clamp);

  return (
    <AbsoluteFill
      style={{
        background: "radial-gradient(ellipse at 50% 43%, #292031, #080810 66%)",
        maskImage: "linear-gradient(black 76%, transparent 84%)",
        opacity: saida,
        pointerEvents: "none",
      }}
    >
      {/* Título da pergunta */}
      <div
        style={{
          position: "absolute",
          top: 250,
          left: 0,
          width: W,
          textAlign: "center",
          opacity: fadeTitulo * apagaRoleta * saida,
          transform: `translateY(${(1 - fadeTitulo) * 24}px)`,
        }}
      >
        <div
          style={{
            color: roleta.cor,
            fontFamily: "Arial Black, Arial, sans-serif",
            fontSize: 82,
            lineHeight: 1.02,
            letterSpacing: 2,
            textShadow: "0 8px 28px rgba(0,0,0,0.8)",
          }}
        >
          {titulo}
        </div>
        <div
          style={{
            marginTop: 18,
            color: "#f4f1e8",
            fontFamily: "Arial, sans-serif",
            fontSize: 34,
            letterSpacing: 8,
            opacity: 0.75,
          }}
        >
          THE WHEEL CHOOSES
        </div>
      </div>

      {/* Roda */}
      <div style={{ opacity: apagaRoleta * saida }}>
        <svg width={W} height={H} style={{ position: "absolute", inset: 0 }}>
          <circle
            cx={CX}
            cy={CY}
            r={RAIO + 34}
            fill="rgba(10, 12, 18, 0.86)"
            stroke={roleta.cor}
            strokeWidth={5}
          />
          <circle cx={CX} cy={CY} r={RAIO + 8} fill="none" stroke="rgba(255,255,255,0.14)" strokeWidth={2} />
          <g transform={`rotate(${giro} ${CX} ${CY})`}>
            {Array.from({ length: total * 6 }, (_, i) => {
              const angulo = (i / (total * 6)) * 360;
              const p1 = ponto(angulo, RAIO - 22);
              const p2 = ponto(angulo, RAIO - 4);
              const forte = i % 6 === 0;
              return (
                <line
                  key={i}
                  x1={p1.x}
                  y1={p1.y}
                  x2={p2.x}
                  y2={p2.y}
                  stroke={forte ? roleta.cor : "rgba(255,255,255,0.35)"}
                  strokeWidth={forte ? 4 : 2}
                />
              );
            })}
            {roleta.criaturas.map((_, i) => {
              const a = (i / total) * 360;
              const p = ponto(a, RAIO - 58);
              return (
                <circle
                  key={i}
                  cx={p.x}
                  cy={p.y}
                  r={10}
                  fill={i === indice ? roleta.cor : "rgba(255,255,255,0.45)"}
                />
              );
            })}
          </g>
          <circle cx={CX} cy={CY} r={72} fill="#0b0d13" stroke={roleta.cor} strokeWidth={4} />
          <text
            x={CX}
            y={CY + 14}
            textAnchor="middle"
            fill={roleta.cor}
            fontFamily="Arial Black, Arial, sans-serif"
            fontSize={44}
          >
            ?
          </text>
          {/* Ponteiro do topo */}
          <path
            d={`M ${CX - 26} ${CY - RAIO - 58} L ${CX + 26} ${CY - RAIO - 58} L ${CX} ${CY - RAIO - 6} Z`}
            fill={roleta.cor}
          />
        </svg>

        {roleta.criaturas.map((criatura, i) => {
          const angulo = (i / total) * 360 + giro;
          const p = ponto(angulo, RAIO + 66);
          const ativa = i === indice && t > roleta.revelar_em - 0.45;
          return (
            <div
              key={criatura.id}
              style={{
                position: "absolute",
                left: p.x - 190,
                top: p.y - 30,
                width: 380,
                textAlign: "center",
                color: ativa ? roleta.cor : "#e9e4d6",
                fontFamily: "Arial Black, Arial, sans-serif",
                fontSize: 36,
                letterSpacing: 0.5,
                textShadow: "0 4px 18px rgba(0,0,0,0.95)",
                opacity: 0.92,
                whiteSpace: "nowrap",
                overflow: "hidden",
                textOverflow: "ellipsis",
              }}
            >
              {criatura.nome}
            </div>
          );
        })}
      </div>

      {/* Revelação */}
      {revelou ? (
        <div
          style={{
            position: "absolute",
            inset: 0,
            opacity: saida,
          }}
        >
          <div
            style={{
              position: "absolute",
              inset: 0,
              backgroundColor: "#fff8e6",
              opacity: flash,
            }}
          />
          <div
            style={{
              position: "absolute",
              top: 424,
              left: 0,
              width: W,
              textAlign: "center",
              opacity: cartao,
              transform: `scale(${escalaCartao})`,
            }}
          >
            <div
              style={{
                color: "#cfc8b4",
                fontFamily: "Arial, sans-serif",
                fontSize: 38,
                letterSpacing: 10,
              }}
            >
              TONIGHT IT IS
            </div>
            <div
              style={{
                margin: "34px auto 22px",
                width: 500,
                height: 500,
                borderRadius: "50%",
                overflow: "hidden",
                border: `6px solid ${roleta.cor}`,
                boxShadow: `0 0 120px ${roleta.cor}55, 0 24px 70px rgba(0,0,0,0.75)`,
                backgroundColor: "#0b0d13",
              }}
            >
              <Img
                src={staticFile(roleta.imagem)}
                style={{ width: "100%", height: "100%", objectFit: "contain" }}
              />
            </div>
            <div
              style={{
                color: roleta.cor,
                fontFamily: "Arial Black, Arial, sans-serif",
                fontSize: 92,
                lineHeight: 1,
                letterSpacing: 1,
                textShadow: "0 10px 36px rgba(0,0,0,0.9)",
              }}
            >
              {roleta.escolhida.nome}
            </div>
            {roleta.escolhida.epiteto ? (
              <div
                style={{
                  marginTop: 18,
                  color: "#efe9da",
                  fontFamily: "Arial, sans-serif",
                  fontSize: 42,
                  letterSpacing: 2,
                }}
              >
                {roleta.escolhida.epiteto}
              </div>
            ) : null}
            <div
              style={{
                marginTop: 36,
                color: "#b9b1a0",
                fontFamily: "Arial, sans-serif",
                fontSize: 32,
                letterSpacing: 6,
              }}
            >
              YOU ARE NEXT
            </div>
          </div>
        </div>
      ) : null}
    </AbsoluteFill>
  );
};
