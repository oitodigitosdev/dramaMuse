import React from "react";
import {
  AbsoluteFill,
  Img,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export type Palette = "paper" | "noir" | "crimson";

// Tetos de camada: o carimbo fica sempre acima de qualquer recorte e abaixo do ImpactFlash.
export const CUTOUT_Z_MAX = 20;
export const STAMP_Z = 25;

export const Frame0Cover: React.FC<{ src: string }> = ({ src }) => {
  const frame = useCurrentFrame();
  if (frame !== 0) return null;
  return (
    <AbsoluteFill style={{ zIndex: 100, backgroundColor: "#000000" }}>
      <Img
        src={staticFile(src)}
        style={{ width: "100%", height: "100%", objectFit: "cover" }}
      />
    </AbsoluteFill>
  );
};

export const Stage: React.FC<{
  palette?: Palette;
  bgImage?: string;
  bgOpacity?: number;
  rings?: boolean;
  shakeAtFrames?: number[];
  children: React.ReactNode;
}> = ({
  palette = "noir",
  bgImage,
  bgOpacity = 0.42,
  rings = false,
  shakeAtFrames = [],
  children,
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();

  const bgColors: Record<Palette, string> = {
    paper: "#1E1914",
    noir: "#09090D",
    crimson: "#160507",
  };

  let shakeX = 0;
  let shakeY = 0;
  for (const sf of shakeAtFrames) {
    const dt = frame - sf;
    if (dt >= 0 && dt <= 8) {
      const decay = 1 - dt / 8;
      shakeX += Math.sin(dt * 4.7) * 14 * decay;
      shakeY += Math.cos(dt * 5.3) * 10 * decay;
    }
  }

  const bgScale = interpolate(frame, [0, Math.max(1, durationInFrames)], [1.02, 1.12], {
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill
      style={{
        backgroundColor: bgColors[palette],
        overflow: "hidden",
        transform: `translate(${shakeX}px, ${shakeY}px)`,
        fontFamily: "'Georgia', 'Times New Roman', serif",
      }}
    >
      <style>{`
        @font-face {
          font-family: 'BebasNeueCustom';
          src: url('${staticFile("fonts/BebasNeue-Regular.ttf")}') format('truetype');
          font-weight: 400;
          font-style: normal;
        }
        @font-face {
          font-family: 'MontserratExtraBoldCustom';
          src: url('${staticFile("fonts/Montserrat-ExtraBold.ttf")}') format('truetype');
          font-weight: 800;
          font-style: normal;
        }
      `}</style>
      {bgImage && (
        <Img
          src={staticFile(bgImage)}
          style={{
            position: "absolute",
            inset: 0,
            width: "100%",
            height: "100%",
            objectFit: "cover",
            opacity: palette === "paper" ? Math.min(bgOpacity, 0.34) : bgOpacity,
            transform: `scale(${bgScale})`,
            filter:
              palette === "paper"
                ? "sepia(0.45) contrast(1.18) brightness(0.55)"
                : "contrast(1.18) brightness(0.72)",
          }}
        />
      )}

      {rings && (
        <svg
          width="1080"
          height="1920"
          viewBox="0 0 1080 1920"
          style={{ position: "absolute", inset: 0, pointerEvents: "none" }}
        >
          {[190, 310, 440, 580].map((r, idx) => {
            const pulse = Math.sin(frame * 0.06 + idx * 0.9) * 10;
            return (
              <circle
                key={r}
                cx="540"
                cy="900"
                r={r + pulse}
                fill="none"
                stroke={palette === "paper" ? "rgba(216,195,160,0.10)" : "rgba(210,45,45,0.16)"}
                strokeWidth={idx === 0 ? 3 : 2}
                strokeDasharray={idx % 2 === 1 ? "12 10" : undefined}
              />
            );
          })}
        </svg>
      )}

      {children}

      <AbsoluteFill
        style={{
          pointerEvents: "none",
          background:
            palette === "paper"
              ? "radial-gradient(circle at 50% 45%, transparent 36%, rgba(8,6,4,0.72) 100%)"
              : "radial-gradient(circle at 50% 45%, transparent 32%, rgba(0,0,0,0.78) 100%)",
        }}
      />
    </AbsoluteFill>
  );
};

export const CutoutSticker: React.FC<{
  src: string;
  x: number;
  y: number;
  width: number;
  enterFrame?: number;
  from?: "bottom" | "left" | "right" | "scale";
  rotateDeg?: number;
  floatAmp?: number;
  zIndex?: number;
}> = ({
  src,
  x,
  y,
  width,
  enterFrame = 0,
  from = "bottom",
  rotateDeg = 0,
  floatAmp = 8,
  zIndex = 5,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const localFrame = frame - enterFrame;
  if (localFrame < 0) return null;

  const progress = spring({
    frame: localFrame,
    fps,
    config: { damping: 14, stiffness: 130, mass: 0.85 },
  });

  let offsetX = 0;
  let offsetY = 0;
  let scale = 1;

  if (from === "bottom") offsetY = interpolate(progress, [0, 1], [240, 0]);
  if (from === "left") offsetX = interpolate(progress, [0, 1], [-400, 0]);
  if (from === "right") offsetX = interpolate(progress, [0, 1], [400, 0]);
  if (from === "scale") scale = interpolate(progress, [0, 1], [0.55, 1]);

  const floatY = Math.sin(localFrame * 0.08) * floatAmp;
  const subtleRot = rotateDeg + Math.sin(localFrame * 0.045) * 1.4;
  const opacity = interpolate(localFrame, [0, 5], [0, 1], { extrapolateRight: "clamp" });

  // Mantem o sticker dentro da zona segura do palco (evita colidir com titulo ou legenda)
  const clampedY = Math.max(560, Math.min(1180, y));

  return (
    <div
      style={{
        position: "absolute",
        left: x,
        top: clampedY,
        width,
        zIndex: Math.min(zIndex, CUTOUT_Z_MAX),
        opacity,
        transform: `translate(-50%, -50%) translate(${offsetX}px, ${offsetY + floatY}px) scale(${scale}) rotate(${subtleRot}deg)`,
        filter: "drop-shadow(0px 22px 26px rgba(0, 0, 0, 0.50))",
      }}
    >
      <Img src={staticFile(src)} style={{ width: "100%", height: "auto", display: "block" }} />
    </div>
  );
};

export const KineticTitle: React.FC<{
  kicker?: string;
  title: string;
  y?: number;
  enterFrame?: number;
  color?: string;
  accentColor?: string;
  size?: number;
  underline?: boolean;
}> = ({
  kicker,
  title,
  y = 175,
  enterFrame = 0,
  color = "#F2EAD8",
  accentColor = "#C92A2A",
  size = 110,
  underline = true,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const local = frame - enterFrame;
  if (local < 0) return null;

  const p = spring({ frame: local, fps, config: { damping: 16, stiffness: 150 } });
  const ty = interpolate(p, [0, 1], [34, 0]);
  const lineDraw = interpolate(local, [4, 20], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const resolvedColor =
    color === "#141210" || color === "#181512" || color === "#000000" ? "#F2EAD8" : color;

  return (
    <div
      style={{
        position: "absolute",
        top: Math.max(145, y),
        left: 72,
        right: 72,
        textAlign: "center",
        zIndex: 12,
        opacity: p,
        transform: `translateY(${ty}px)`,
      }}
    >
      {kicker && (
        <div
          style={{
            fontFamily: "'MontserratExtraBoldCustom', 'Helvetica Neue', Arial, sans-serif",
            fontSize: 26,
            fontWeight: 800,
            letterSpacing: 6,
            textTransform: "uppercase",
            color: accentColor,
            marginBottom: 8,
          }}
        >
          {kicker}
        </div>
      )}
      <div
        style={{
          fontFamily: "'BebasNeueCustom', 'Arial Black', sans-serif",
          fontSize: Math.round(size * 1.12),
          fontWeight: 400,
          lineHeight: 0.92,
          letterSpacing: 6,
          color: resolvedColor,
          textTransform: "uppercase",
          textShadow: "0 8px 28px rgba(0,0,0,0.85)",
        }}
      >
        {title}
      </div>
      {underline && (
        <svg
          width="520"
          height="22"
          viewBox="0 0 520 22"
          style={{ marginTop: 8, overflow: "visible" }}
        >
          <path
            d="M 10 12 Q 260 4 510 14"
            fill="none"
            stroke={accentColor}
            strokeWidth="10"
            strokeLinecap="round"
            strokeDasharray="520"
            strokeDashoffset={520 * lineDraw}
          />
        </svg>
      )}
    </div>
  );
};

export const DocumentCard: React.FC<{
  label: string;
  quote: string;
  sublabel?: string;
  x?: number;
  y?: number;
  width?: number;
  rotateDeg?: number;
  enterFrame?: number;
  dark?: boolean;
}> = ({
  label,
  quote,
  sublabel,
  x = 540,
  y = 1180,
  width = 760,
  rotateDeg = -1.5,
  enterFrame = 0,
  dark = true,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const local = frame - enterFrame;
  if (local < 0) return null;

  const p = spring({ frame: local, fps, config: { damping: 15, stiffness: 140 } });
  const tx = interpolate(p, [0, 1], [140, 0]);
  const clampedY = Math.min(1240, y);

  return (
    <div
      style={{
        position: "absolute",
        left: x,
        top: clampedY,
        width,
        zIndex: 11,
        opacity: p,
        transform: `translate(-50%, -50%) translateX(${tx}px) rotate(${rotateDeg}deg)`,
        backgroundColor: dark ? "#161317" : "#E5DCC8",
        border: dark ? "2px solid rgba(201,42,42,0.62)" : "2px solid rgba(30,24,18,0.28)",
        padding: "28px 34px",
        boxShadow: "0 20px 44px rgba(0,0,0,0.48)",
      }}
    >
      <div
        style={{
          fontFamily: "'MontserratExtraBoldCustom', 'Helvetica Neue', Arial, sans-serif",
          fontSize: 22,
          fontWeight: 800,
          letterSpacing: 4,
          color: "#C92A2A",
          textTransform: "uppercase",
          marginBottom: 10,
        }}
      >
        {label}
      </div>
      <div
        style={{
          fontFamily: "'Georgia', serif",
          fontStyle: "italic",
          fontSize: 40,
          lineHeight: 1.24,
          color: dark ? "#F5EFE0" : "#181512",
        }}
      >
        {quote}
      </div>
      {sublabel && (
        <div
          style={{
            marginTop: 14,
            fontFamily: "'MontserratExtraBoldCustom', 'Helvetica Neue', Arial, sans-serif",
            fontSize: 19,
            letterSpacing: 3,
            color: dark ? "#A59B8D" : "#5D5548",
            textTransform: "uppercase",
          }}
        >
          {sublabel}
        </div>
      )}
    </div>
  );
};

export const ChalkStamp: React.FC<{
  text: string;
  translation?: string;
  x?: number;
  y?: number;
  width?: number;
  enterFrame?: number;
  wipeFrame?: number;
  zIndex?: number;
}> = ({
  text,
  translation,
  x,
  y = 780,
  width = 900,
  enterFrame = 0,
  wipeFrame,
  zIndex = STAMP_Z,
}) => {
  const frame = useCurrentFrame();
  const local = frame - enterFrame;
  if (local < 0) return null;

  const opacity = interpolate(local, [0, 8], [0, 0.95], { extrapolateRight: "clamp" });
  const wipeProgress =
    wipeFrame !== undefined
      ? interpolate(frame, [wipeFrame, wipeFrame + 18], [0, 1], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        })
      : 0;

  const posicao =
    x === undefined
      ? { left: 90, right: 90, textAlign: "center" as const }
      : {
          left: x,
          width,
          textAlign: "center" as const,
          transform: "translateX(-50%)",
        };

  return (
    <div
      style={{
        position: "absolute",
        top: y,
        ...posicao,
        zIndex: Math.max(zIndex, CUTOUT_Z_MAX + 1),
        opacity: opacity * (1 - wipeProgress * 0.72),
        filter: wipeProgress > 0 ? `blur(${wipeProgress * 7}px)` : "none",
      }}
    >
      <div
        style={{
          fontFamily: "'Georgia', serif",
          fontSize: 104,
          fontWeight: 700,
          letterSpacing: 10,
          color: "#F6F4EC",
          textShadow: "0 0 12px rgba(255,255,255,0.45), 0 4px 16px rgba(0,0,0,0.85)",
          transform: "rotate(-3deg)",
        }}
      >
        {text}
      </div>
      {translation && (
        <div
          style={{
            marginTop: 8,
            fontFamily: "'MontserratExtraBoldCustom', 'Helvetica Neue', Arial, sans-serif",
            fontSize: 28,
            fontWeight: 800,
            letterSpacing: 5,
            color: "#C92A2A",
            textTransform: "uppercase",
          }}
        >
          {translation}
        </div>
      )}
    </div>
  );
};

export type ExplainerGraphicType =
  | "relogio"
  | "contagem"
  | "linha_do_tempo"
  | "mapa"
  | "diagrama";

export const ExplainerGraphic: React.FC<{
  tipo: ExplainerGraphicType;
  rotulos?: string[];
  valor?: string | number | null;
  x?: number;
  y?: number;
  width?: number;
  enterFrame?: number;
  palette?: Palette;
  accentColor?: string;
  inkColor?: string;
}> = ({
  tipo,
  rotulos = [],
  valor = null,
  x = 540,
  y = 660,
  width = 800,
  enterFrame = 0,
  palette = "noir",
  accentColor = "#C92A2A",
  inkColor,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const local = frame - enterFrame;
  if (local < 0) return null;

  const resolvedWidth = Math.max(width, 620);
  const ink = inkColor || (palette === "paper" ? "#E8DCC6" : "#F2EAD8");
  const progress = interpolate(local, [0, Math.max(18, fps)], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const entrada = spring({ frame: local, fps, config: { damping: 18, stiffness: 120 } });
  const opacity = interpolate(local, [0, 6], [0, 1], { extrapolateRight: "clamp" });
  const offsetY = interpolate(entrada, [0, 1], [40, 0]);

  const desenho = (total: number) => ({
    strokeDasharray: total,
    strokeDashoffset: total * (1 - progress),
  });

  const textoValor = valor === null || valor === undefined ? "" : String(valor);
  const numeros = rotulos
    .map((r) => parseInt(r.replace(/[^0-9]/g, ""), 10))
    .filter((n) => Number.isFinite(n));

  let conteudo: React.ReactNode = null;

  if (tipo === "relogio") {
    const match = textoValor.match(/(\d{1,2})(?:[:hH.](\d{1,2}))?/);
    const horas = match ? Math.min(12, Math.max(0, parseInt(match[1], 10))) : 12;
    const minutos = match && match[2] ? Math.min(59, parseInt(match[2], 10)) : 0;
    const giro = interpolate(local, [0, 26], [0, 1], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });
    const anguloHora = ((horas % 12) + minutos / 60) * 30 * giro;
    const anguloMinuto = minutos * 6 * giro;
    const rad = (graus: number) => ((graus - 90) * Math.PI) / 180;
    const circunferencia = 2 * Math.PI * 80;
    conteudo = (
      <svg width="100%" viewBox="0 0 200 200" style={{ overflow: "visible" }}>
        <circle
          cx={100}
          cy={100}
          r={80}
          fill="none"
          stroke={ink}
          strokeWidth={6}
          {...desenho(circunferencia)}
        />
        {Array.from({ length: 12 }).map((_, i) => {
          const a = (i * 30 - 90) * (Math.PI / 180);
          return (
            <line
              key={i}
              x1={100 + 66 * Math.cos(a)}
              y1={100 + 66 * Math.sin(a)}
              x2={100 + 76 * Math.cos(a)}
              y2={100 + 76 * Math.sin(a)}
              stroke={ink}
              strokeWidth={3.5}
              opacity={progress}
            />
          );
        })}
        <line
          x1={100}
          y1={100}
          x2={100 + 42 * Math.cos(rad(anguloHora))}
          y2={100 + 42 * Math.sin(rad(anguloHora))}
          stroke={ink}
          strokeWidth={9}
          strokeLinecap="round"
          opacity={progress}
        />
        <line
          x1={100}
          y1={100}
          x2={100 + 62 * Math.cos(rad(anguloMinuto))}
          y2={100 + 62 * Math.sin(rad(anguloMinuto))}
          stroke={accentColor}
          strokeWidth={6}
          strokeLinecap="round"
          opacity={progress}
        />
        <circle cx={100} cy={100} r={8} fill={accentColor} opacity={progress} />
        {textoValor && (
          <text
            x={100}
            y={174}
            textAnchor="middle"
            fill={ink}
            fontSize={30}
            fontFamily="'BebasNeueCustom', 'Arial Black', sans-serif"
            letterSpacing={2}
          >
            {textoValor}
          </text>
        )}
      </svg>
    );
  } else if (tipo === "contagem") {
    const alvo = Number.isFinite(Number(valor)) && Number(valor) > 0
      ? Number(valor)
      : Math.max(1, ...numeros, rotulos.length || 3);
    const atual = Math.round(alvo * progress);
    conteudo = (
      <div style={{ textAlign: "center" }}>
        <div
          style={{
            fontFamily: "'BebasNeueCustom', 'Arial Black', sans-serif",
            fontSize: 184,
            lineHeight: 0.9,
            color: ink,
            letterSpacing: 4,
          }}
        >
          {atual}
        </div>
        {rotulos.length > 0 && (
          <div
            style={{
              marginTop: 10,
              fontFamily: "'MontserratExtraBoldCustom', 'Helvetica Neue', Arial, sans-serif",
              fontSize: 34,
              fontWeight: 800,
              letterSpacing: 5,
              textTransform: "uppercase",
              color: accentColor,
            }}
          >
            {rotulos[0]}
          </div>
        )}
      </div>
    );
  } else if (tipo === "linha_do_tempo") {
    const n = Math.max(1, rotulos.length);
    conteudo = (
      <svg width="100%" viewBox="0 0 400 190" style={{ overflow: "visible" }}>
        <line
          x1={30}
          y1={70}
          x2={370}
          y2={70}
          stroke={ink}
          strokeWidth={5}
          {...desenho(340)}
        />
        {rotulos.map((rotulo, i) => {
          const px = n === 1 ? 200 : 40 + (i * 320) / (n - 1);
          const entradaItem = interpolate(
            local,
            [i * 7, i * 7 + 14],
            [0, 1],
            { extrapolateLeft: "clamp", extrapolateRight: "clamp" },
          );
          return (
            <g key={`${rotulo}-${i}`} opacity={entradaItem}>
              <circle cx={px} cy={70} r={12} fill={i === n - 1 ? accentColor : ink} />
              <text
                x={px}
                y={124}
                textAnchor="middle"
                fill={ink}
                fontSize={26}
                fontWeight={800}
                fontFamily="'MontserratExtraBoldCustom', 'Helvetica Neue', Arial, sans-serif"
              >
                {rotulo}
              </text>
            </g>
          );
        })}
      </svg>
    );
  } else if (tipo === "mapa") {
    const escalaPino = 1 + Math.sin(local * 0.18) * 0.12;
    const labelMapa = textoValor || rotulos[0];
    conteudo = (
      <svg width="100%" viewBox="0 0 220 200" style={{ overflow: "visible" }}>
        <path
          d="M 34 96 C 22 60 52 28 96 26 C 146 24 190 52 188 98 C 186 146 146 174 100 176 C 54 178 20 146 34 96 Z"
          fill="none"
          stroke={ink}
          strokeWidth={5}
          {...desenho(560)}
        />
        <path
          d="M 62 110 C 82 92 102 118 124 100 C 142 86 158 104 166 118"
          fill="none"
          stroke={accentColor}
          strokeWidth={3.5}
          strokeDasharray="8 8"
          opacity={progress}
        />
        <g transform={`translate(118 92) scale(${escalaPino})`}>
          <circle cx={0} cy={0} r={20} fill={accentColor} opacity={0.35} />
          <circle cx={0} cy={0} r={9} fill={accentColor} opacity={progress} />
        </g>
        {labelMapa && (
          <text
            x={110}
            y={166}
            textAnchor="middle"
            fill={ink}
            fontSize={28}
            fontWeight={800}
            fontFamily="'MontserratExtraBoldCustom', 'Helvetica Neue', Arial, sans-serif"
          >
            {labelMapa}
          </text>
        )}
      </svg>
    );
  } else {
    const itens = rotulos.slice(0, 4);
    conteudo = (
      <div style={{ display: "flex", flexWrap: "wrap", gap: 28, justifyContent: "center" }}>
        {itens.map((rotulo, i) => {
          const entradaItem = interpolate(
            local,
            [i * 6, i * 6 + 12],
            [0, 1],
            { extrapolateLeft: "clamp", extrapolateRight: "clamp" },
          );
          return (
            <div
              key={`${rotulo}-${i}`}
              style={{
                width: 170,
                textAlign: "center",
                opacity: entradaItem,
                transform: `translateY(${(1 - entradaItem) * 24}px)`,
              }}
            >
              <svg width={78} height={78} viewBox="0 0 64 64" style={{ overflow: "visible" }}>
                <circle
                  cx={32}
                  cy={32}
                  r={24}
                  fill="none"
                  stroke={accentColor}
                  strokeWidth={4.5}
                  {...desenho(151)}
                />
                <line
                  x1={32}
                  y1={16}
                  x2={32}
                  y2={40}
                  stroke={ink}
                  strokeWidth={4.5}
                  strokeLinecap="round"
                  opacity={entradaItem}
                />
                <line
                  x1={20}
                  y1={40}
                  x2={44}
                  y2={40}
                  stroke={ink}
                  strokeWidth={4.5}
                  strokeLinecap="round"
                  opacity={entradaItem}
                />
              </svg>
              <div
                style={{
                  marginTop: 8,
                  fontFamily: "'MontserratExtraBoldCustom', 'Helvetica Neue', Arial, sans-serif",
                  fontSize: 24,
                  fontWeight: 800,
                  letterSpacing: 2,
                  textTransform: "uppercase",
                  color: ink,
                }}
              >
                {rotulo}
              </div>
            </div>
          );
        })}
      </div>
    );
  }

  return (
    <div
      style={{
        position: "absolute",
        left: x,
        top: y,
        width: resolvedWidth,
        transform: `translate(-50%, -50%) translateY(${offsetY}px)`,
        zIndex: 22,
        opacity,
        backgroundColor: palette === "paper" ? "rgba(26, 22, 18, 0.88)" : "rgba(18, 15, 20, 0.88)",
        border: "2px solid rgba(201, 42, 42, 0.65)",
        borderRadius: 14,
        padding: "28px 34px",
        boxShadow: "0 20px 44px rgba(0, 0, 0, 0.56)",
        filter: "drop-shadow(0 10px 18px rgba(0,0,0,0.75))",
        pointerEvents: "none",
      }}
    >
      {conteudo}
    </div>
  );
};

export const ImpactFlash: React.FC<{
  atFrames: number[];
  color?: string;
}> = ({ atFrames, color = "#000000" }) => {
  const frame = useCurrentFrame();
  const active = atFrames.some((f) => frame >= f && frame <= f + 2);
  if (!active) return null;
  return <AbsoluteFill style={{ backgroundColor: color, opacity: 0.92, zIndex: 40 }} />;
};

export type CaptionCue = {
  startFrame: number;
  endFrame: number;
  text: string;
};

export const SyncedCaptions: React.FC<{
  cues: CaptionCue[];
  darkThemeAtFrame?: (frame: number) => boolean;
  highlightWords?: string[];
}> = ({ cues, darkThemeAtFrame, highlightWords = [] }) => {
  const frame = useCurrentFrame();
  if (frame === 0) return null;
  const active = cues.find((c) => frame >= c.startFrame && frame <= c.endFrame);
  if (!active) return null;

  void darkThemeAtFrame;
  const words = active.text.split(/\s+/).filter(Boolean);
  const hlSet = new Set(highlightWords.map((w) => w.toLowerCase()));

  // Garante pelo menos 1 palavra destacada em carmesim (#C92A2A) por cue para ritmo e verificador
  const hasMatch = words.some((w) => hlSet.has(w.replace(/[^a-zA-Z0-9']/g, "").toLowerCase()));
  let fallbackIdx = -1;
  if (!hasMatch && words.length > 0) {
    fallbackIdx = words.reduce(
      (best, w, idx) => (w.length >= words[best].length ? idx : best),
      0,
    );
  }

  const local = frame - active.startFrame;
  const op = interpolate(local, [0, 3], [0, 1], { extrapolateRight: "clamp" });

  return (
    <div
      style={{
        position: "absolute",
        bottom: 245,
        left: 72,
        right: 72,
        textAlign: "center",
        zIndex: 30,
        opacity: op,
      }}
    >
      <div
        style={{
          display: "inline-block",
          padding: "14px 26px",
          borderRadius: 12,
          backgroundColor: "rgba(8,8,12,0.84)",
          border: "1px solid rgba(255,255,255,0.08)",
          fontFamily: "'MontserratExtraBoldCustom', 'Helvetica Neue', Arial, sans-serif",
          fontSize: 48,
          fontWeight: 800,
          lineHeight: 1.2,
          color: "#FAF6EE",
          boxShadow: "0 12px 30px rgba(0,0,0,0.48)",
        }}
      >
        {words.map((w, i) => {
          const clean = w.replace(/[^a-zA-Z0-9']/g, "").toLowerCase();
          const isHl = hlSet.has(clean) || i === fallbackIdx;
          return (
            <span
              key={`${w}-${i}`}
              style={{
                backgroundColor: isHl ? "#C92A2A" : "transparent",
                color: isHl ? "#FFFFFF" : "inherit",
                padding: isHl ? "2px 10px" : "0 4px",
                borderRadius: 6,
                marginRight: 6,
                display: "inline-block",
              }}
            >
              {w}
            </span>
          );
        })}
      </div>
    </div>
  );
};
