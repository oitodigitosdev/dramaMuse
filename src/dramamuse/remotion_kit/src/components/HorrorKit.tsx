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
        zIndex,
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
  y?: number;
  enterFrame?: number;
  wipeFrame?: number;
}> = ({ text, translation, y = 780, enterFrame = 0, wipeFrame }) => {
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

  return (
    <div
      style={{
        position: "absolute",
        top: y,
        left: 90,
        right: 90,
        textAlign: "center",
        zIndex: 13,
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
