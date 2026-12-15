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
import type { PilotoProps, RoletaCfg } from "./types";
import { Legenda } from "./Legenda";

const W = 1080;
const H = 1920;
const CX = W / 2;
const CY = 840;
const RAIO = 270;
const RAIO_ROTULO = RAIO + 88;
const VOLTAS = 4;
const MARGEM = 24;
const LARGURA_MAX_ROTULO = 340;
const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

const ponto = (angulo: number, raio: number) => {
  const rad = (angulo * Math.PI) / 180;
  return { x: CX + raio * Math.sin(rad), y: CY - raio * Math.cos(rad) };
};

const easeOut = Easing.out(Easing.cubic);

export const Roleta: React.FC<{ roleta: RoletaCfg; episodio: PilotoProps }> = ({ roleta, episodio }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  const cena = episodio.cenas.find((c) => t >= c.ini && t < c.fim);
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
  // Velocidade angular em graus por frame: desfoca a roda no giro rápido.
  const giroAnterior = interpolate(Math.max(0, t - 1 / fps), [inicioGiro, fimGiro], [0, alvo], {
    ...clamp,
    easing: easeOut,
  });
  const desfoqueGiro = Math.min(5, Math.abs(giro - giroAnterior) * 0.12);

  const saida = interpolate(t, [roleta.fim - 0.18, roleta.fim], [1, 0], clamp);
  const revelou = t >= roleta.revelar_em;
  const desdeRevelou = Math.max(0, t - roleta.revelar_em);

  const flash = interpolate(desdeRevelou, [0, 0.05, 0.22], [1, 0.75, 0], clamp);
  const apagaRoleta = interpolate(desdeRevelou, [0, 0.16], [1, 0], clamp);
  const encolheRoda = interpolate(desdeRevelou, [0, 0.2], [1, 0.9], {
    ...clamp,
    easing: easeOut,
  });
  const cartao = interpolate(desdeRevelou, [0.02, 0.15], [0, 1], {
    ...clamp,
    easing: easeOut,
  });
  const escalaCartao = interpolate(desdeRevelou, [0.04, 0.32], [0.82, 1], {
    ...clamp,
    easing: Easing.out(Easing.back(1.35)),
  });
  // Pontapé final rumo à ameaça: a revelação avança para a câmera e desfoca
  // enquanto a cena de baixo assume.
  const escalaSaida = interpolate(t, [roleta.fim - 0.45, roleta.fim], [1, 1.12], {
    ...clamp,
    easing: Easing.in(Easing.cubic),
  });
  const desfoqueSaida = interpolate(t, [roleta.fim - 0.14, roleta.fim], [0, 7], clamp);
  const impulso = roleta.fim - roleta.revelar_em;
  const pushRetrato = interpolate(desdeRevelou, [0, Math.max(0.4, impulso)], [1, 1.08], clamp);

  const titulo = (roleta.pergunta.split(/[.!]\s+/).pop() || roleta.pergunta).toUpperCase();
  const fonteTitulo = titulo.length > 26 ? 58 : titulo.length > 18 ? 70 : 82;
  const fadeTitulo = interpolate(t, [0, 0.3], [0.9, 1], clamp);

  // Rótulos: largura pela corda entre setores, então nomes vizinhos nunca se
  // encostam; caem sempre dentro da tela e nunca sobem por cima do título.
  const maiorNome = Math.max(4, ...roleta.criaturas.map((c) => c.nome.length));
  const larguraRotulo = Math.max(
    180,
    Math.min(LARGURA_MAX_ROTULO, 2 * RAIO_ROTULO * Math.sin(Math.PI / total) * 0.94),
  );
  const fonteRotulo = Math.max(24, Math.min(34, (larguraRotulo - 34) / (maiorNome * 0.62)));

  return (
    <AbsoluteFill
      style={{
        background: "radial-gradient(ellipse at 50% 45%, #2b2234, #080810 68%)",
        opacity: saida,
        pointerEvents: "none",
      }}
    >
      {/* Título da pergunta */}
      <div
        style={{
          position: "absolute",
          top: 214,
          left: 0,
          width: W,
          textAlign: "center",
          opacity: fadeTitulo * apagaRoleta * saida,
          transform: `translateY(${(1 - fadeTitulo) * 20}px)`,
        }}
      >
        <div
          style={{
            maxWidth: 940,
            margin: "0 auto",
            color: roleta.cor,
            fontFamily: "Arial Black, Arial, sans-serif",
            fontSize: fonteTitulo,
            lineHeight: 1.04,
            letterSpacing: 1,
            textShadow: "0 8px 28px rgba(0,0,0,0.85)",
          }}
        >
          {titulo}
        </div>
        <div
          style={{
            marginTop: 16,
            color: "#f4f1e8",
            fontFamily: "Arial, sans-serif",
            fontSize: 32,
            letterSpacing: 8,
            opacity: 0.72,
          }}
        >
          THE WHEEL CHOOSES
        </div>
      </div>

      {/* Roda */}
      <div
        style={{
          opacity: apagaRoleta * saida,
          transform: `scale(${encolheRoda})`,
          transformOrigin: `${CX}px ${CY}px`,
        }}
      >
        <svg width={W} height={H} style={{ position: "absolute", inset: 0 }}>
          <circle
            cx={CX}
            cy={CY}
            r={RAIO + 34}
            fill="rgba(10, 12, 18, 0.88)"
            stroke={roleta.cor}
            strokeWidth={5}
          />
          <circle cx={CX} cy={CY} r={RAIO + 8} fill="none" stroke="rgba(255,255,255,0.14)" strokeWidth={2} />
          <g
            transform={`rotate(${giro} ${CX} ${CY})`}
            style={{ filter: desfoqueGiro > 0.3 ? `blur(${desfoqueGiro}px)` : undefined }}
          >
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
          const p = ponto(angulo, RAIO_ROTULO);
          const ativa = i === indice && t > roleta.revelar_em - 0.45;
          const left = Math.min(
            W - MARGEM - larguraRotulo,
            Math.max(MARGEM, p.x - larguraRotulo / 2),
          );
          const top = Math.max(408, p.y - 26);
          return (
            <div
              key={criatura.id}
              style={{
                position: "absolute",
                left,
                top,
                width: larguraRotulo,
                boxSizing: "border-box",
                padding: "7px 14px",
                borderRadius: 999,
                textAlign: "center",
                background: ativa ? `${roleta.cor}26` : "rgba(6, 8, 14, 0.55)",
                border: ativa ? `1.5px solid ${roleta.cor}` : "1px solid rgba(255,255,255,0.12)",
                color: ativa ? roleta.cor : "#e9e4d6",
                fontFamily: "Arial Black, Arial, sans-serif",
                fontSize: fonteRotulo,
                lineHeight: 1.15,
                letterSpacing: 0.3,
                textShadow: "0 3px 12px rgba(0,0,0,0.95)",
                opacity: ativa ? 1 : 0.9,
                transform: ativa ? "scale(1.06)" : undefined,
                whiteSpace: "nowrap",
                overflow: "hidden",
                textOverflow: "ellipsis",
                filter: desfoqueGiro > 0.3 ? `blur(${desfoqueGiro * 0.6}px)` : undefined,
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
            transform: `scale(${escalaSaida})`,
            transformOrigin: `${CX}px ${CY}px`,
            filter: desfoqueSaida > 0.2 ? `blur(${desfoqueSaida}px)` : undefined,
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
          {/* Anel de impacto saindo do centro da roda */}
          {desdeRevelou < 0.7 ? (
            <div
              style={{
                position: "absolute",
                left: CX,
                top: CY,
                width: 520,
                height: 520,
                borderRadius: "50%",
                border: `8px solid ${roleta.cor}`,
                opacity: interpolate(desdeRevelou, [0, 0.45], [0.9, 0], clamp),
                transform: `translate(-50%, -50%) scale(${interpolate(desdeRevelou, [0, 0.5], [0.4, 1.8], clamp)})`,
              }}
            />
          ) : null}
          <div
            style={{
              position: "absolute",
              inset: 0,
              paddingBottom: 160,
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              justifyContent: "center",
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
                margin: "30px auto 22px",
                width: 500,
                height: 500,
                borderRadius: "50%",
                overflow: "hidden",
                border: `6px solid ${roleta.cor}`,
                boxShadow: `0 0 120px ${roleta.cor}55, 0 24px 70px rgba(0,0,0,0.75)`,
                backgroundColor: "#0b0d13",
                transform: `scale(${pushRetrato})`,
              }}
            >
              <Img
                src={staticFile(roleta.imagem)}
                style={{ width: "100%", height: "100%", objectFit: "contain" }}
              />
            </div>
            <div
              style={{
                maxWidth: 940,
                color: roleta.cor,
                fontFamily: "Arial Black, Arial, sans-serif",
                fontSize: 92,
                lineHeight: 1,
                letterSpacing: 1,
                textAlign: "center",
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
                  textAlign: "center",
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
      {cena ? <Legenda palavras={episodio.palavras ?? []} cena={cena} tempo={t} fps={fps} /> : null}
    </AbsoluteFill>
  );
};
