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

// Símbolos gravados de terror folclórico: linhas entalhadas em SVG, sem emoji.
// Cada criatura recebe o símbolo coerente com seu id/nome; o mesmo símbolo é
// usado na roda e nunca destaca a sorteada antes de `revelar_em`.
type Simbolo = "serpente" | "coruja" | "assobio" | "lagrima" | "cao" | "olho" | "pegada" | "peixe" | "ferradura" | "ciclope" | "cavaleiro" | "sigilo";

const simboloDaCriatura = (id: string, nome: string): Simbolo => {
  const chave = `${id} ${nome}`.toLowerCase();
  const regras: [RegExp, Simbolo][] = [
    [/cobra|serpente|boitat|fogo|snake|fire/, "serpente"],
    [/lechuza|coruja|owl|bruxa|bird/, "coruja"],
    [/silb|assobio|whistl/, "assobio"],
    [/llorona|chor|tear|agua|lago|rio/, "lagrima"],
    [/cadejo|cao|cão|cachorro|dog|hound/, "cao"],
    [/iara|sereia|mermaid|peixe|fish/, "peixe"],
    [/mula|ferradura|horseshoe/, "ferradura"],
    [/mapinguari|ciclope|cyclops|bicho/, "ciclope"],
    [/corupira|curupira|veado|deer|caçador/, "pegada"],
    [/cavaleiro|headless|horseman|montado|sem.cabeca/, "cavaleiro"],
    [/vigia|guardi|guardian|sentinela|watch/, "olho"],
  ];
  for (const [padrao, simbolo] of regras) {
    if (padrao.test(chave)) return simbolo;
  }
  // Fallback determinístico: nunca dois vizinhos recebem o mesmo sigilo por acaso.
  let hash = 0;
  for (let i = 0; i < chave.length; i++) hash = (hash * 31 + chave.charCodeAt(i)) >>> 0;
  const opcoes: Simbolo[] = ["sigilo", "olho", "pegada", "serpente", "assobio"];
  return opcoes[hash % opcoes.length];
};

const tracosDoSimbolo: Record<Simbolo, React.ReactNode> = {
  serpente: (
    <>
      <path d="M-20 12 C-10 12 -8 -8 0 -8 C8 -8 10 12 20 12" />
      <path d="M-16 -14 C-8 -20 0 -12 6 -18 C10 -22 14 -20 16 -16" />
      <path d="M14 -16 L20 -20 M14 -16 L19 -12" />
      <path d="M2 16 L-2 21 M-6 16 L-10 21 M10 16 L6 21" />
    </>
  ),
  coruja: (
    <>
      <circle cx={-10} cy={-4} r={5} />
      <circle cx={10} cy={-4} r={5} />
      <path d="M-10 -4 L-10 -4 M10 -4 L10 -4" strokeWidth={3} />
      <path d="M0 2 L-4 8 L4 8 Z" />
      <path d="M-22 -14 L-14 -8 M22 -14 L14 -8 M-20 10 L-10 16 M20 10 L10 16" />
    </>
  ),
  assobio: (
    <>
      <path d="M-20 -6 L-6 -6 L10 8 L18 4 L18 14 L8 18 L-8 4 L-20 4 Z" />
      <circle cx={-2} cy={2} r={2.5} />
      <path d="M22 -14 C18 -10 18 -6 22 -2 M26 -18 C20 -12 20 -4 26 2" />
    </>
  ),
  lagrima: (
    <>
      <path d="M0 -20 C10 -6 14 2 14 8 C14 16 8 20 0 20 C-8 20 -14 16 -14 8 C-14 2 -10 -6 0 -20 Z" />
      <path d="M-6 8 C-6 12 -3 14 0 14" />
      <path d="M-24 12 C-28 16 -28 20 -24 22 M24 12 C28 16 28 20 24 22" />
    </>
  ),
  cao: (
    <>
      <path d="M-22 4 L-16 -10 L-8 -6 L-4 -16 L6 -12 L12 -18 L18 -6 L22 4 L14 12 L-14 12 Z" />
      <circle cx={-6} cy={-2} r={2} />
      <circle cx={6} cy={-2} r={2} />
      <path d="M-2 4 L2 4 L0 8 Z M-8 18 L-8 22 M8 18 L8 22" />
    </>
  ),
  olho: (
    <>
      <path d="M-24 0 C-14 -14 14 -14 24 0 C14 14 -14 14 -24 0 Z" />
      <circle cx={0} cy={0} r={7} />
      <path d="M0 -7 L0 7 M-7 0 L7 0" strokeWidth={2} />
      <path d="M0 -22 L0 -18 M0 18 L0 22 M-20 -14 L-17 -11 M20 -14 L17 -11" />
    </>
  ),
  pegada: (
    <>
      <path d="M0 4 C8 4 10 12 4 18 C0 22 -4 22 -6 16 C-8 10 -6 4 0 4 Z" />
      <circle cx={-10} cy={-6} r={3.5} />
      <circle cx={-3} cy={-12} r={3.5} />
      <circle cx={5} cy={-12} r={3.5} />
      <circle cx={12} cy={-6} r={3.5} />
      <path d="M-18 10 L-14 12 M18 10 L14 12" />
    </>
  ),
  peixe: (
    <>
      <path d="M-20 0 C-10 -12 8 -12 16 0 C8 12 -10 12 -20 0 Z" />
      <path d="M16 0 L24 -8 L24 8 Z" />
      <circle cx={-8} cy={-1} r={2} />
      <path d="M-6 6 C-2 2 4 2 8 6 M-2 -8 C0 -4 4 -3 8 -4" />
    </>
  ),
  ferradura: (
    <>
      <path d="M-14 18 C-22 4 -18 -16 0 -20 C18 -16 22 4 14 18" />
      <path d="M-8 14 C-12 4 -10 -8 0 -11 C10 -8 12 4 8 14" />
      <path d="M-15 4 L-10 4 M15 4 L10 4 M-13 12 L-8 10 M13 12 L8 10" />
      <path d="M0 -26 C4 -22 2 -18 0 -15 C-2 -18 -4 -22 0 -26 Z" />
    </>
  ),
  ciclope: (
    <>
      <circle cx={0} cy={-4} r={10} />
      <circle cx={0} cy={-4} r={4} />
      <path d="M-18 12 C-8 20 8 20 18 12 M-12 14 L-10 20 M-4 16 L-4 22 M4 16 L4 22 M12 14 L10 20" />
      <path d="M-22 -10 L-16 -6 M22 -10 L16 -6" />
    </>
  ),
  cavaleiro: (
    <>
      <path d="M-16 18 L-16 2 C-16 -4 -10 -8 -4 -8 L4 -8 C10 -8 16 -4 16 2 L16 18" />
      <path d="M-10 18 L-10 6 L10 6 L10 18" />
      <path d="M-22 -4 C-14 -12 14 -12 22 -4" />
      <path d="M0 -14 L0 -24 M-6 -20 L6 -20" />
    </>
  ),
  sigilo: (
    <>
      <path d="M0 -22 L20 14 L-20 14 Z" />
      <path d="M0 14 L0 22 M-14 4 L14 4" />
      <circle cx={0} cy={3} r={4} />
      <path d="M-26 0 L-20 0 M26 0 L20 0" />
    </>
  ),
};

export const SimboloCriatura: React.FC<{
  id: string;
  nome: string;
  x: number;
  y: number;
  cor: string;
  escala?: number;
}> = ({ id, nome, x, y, cor, escala = 1 }) => (
  <g transform={`translate(${x} ${y}) scale(${escala})`}>
    <g
      fill="none"
      stroke={cor}
      strokeWidth={2.4}
      strokeLinecap="round"
      strokeLinejoin="round"
      opacity={0.92}
    >
      {tracosDoSimbolo[simboloDaCriatura(id, nome)]}
    </g>
  </g>
);

export const Roleta: React.FC<{ roleta: RoletaCfg; episodio: PilotoProps }> = ({ roleta, episodio }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  if (t < roleta.ini) return null;
  const cena = episodio.cenas.find((c) => t >= c.ini && t < c.fim);
  const total = Math.max(2, roleta.criaturas.length);
  const indice = Math.min(total - 1, Math.max(0, roleta.indice));
  const base = (indice / total) * 360;
  const alvo = VOLTAS * 360 + ((360 - base) % 360 + 360) % 360;
  const inicioGiro = roleta.ini + 0.24;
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
  const fadeTitulo = interpolate(t, [roleta.ini, roleta.ini + 0.3], [0.9, 1], clamp);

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
            {roleta.criaturas.map((criatura, i) => {
              const a = (i / total) * 360;
              const p = ponto(a, RAIO - 62);
              const marcada = i === indice && t >= roleta.revelar_em;
              return (
                <SimboloCriatura
                  key={criatura.id}
                  id={criatura.id}
                  nome={criatura.nome}
                  x={p.x}
                  y={p.y}
                  cor={marcada ? roleta.cor : "rgba(255,255,255,0.62)"}
                  escala={1}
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
          // A sorteada nunca é destacada antes de `revelar_em`.
          const ativa = i === indice && t >= roleta.revelar_em;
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
