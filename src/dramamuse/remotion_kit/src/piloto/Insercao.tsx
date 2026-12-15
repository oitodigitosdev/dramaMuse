import React from "react";
import { Easing, Img, interpolate, staticFile } from "remotion";
import type { InsercaoCfg } from "./types";

type InsercaoProps = {
  insercao: InsercaoCfg;
  frame: number;
  fps: number;
  /** Tempo absoluto (s) para revelar as linhas na palavra certa. */
  tempo?: number;
};

const easeOut = Easing.out(Easing.cubic);

/** Tamanhos em 1080x1920: 58 px no título e 40 px nas linhas (fixos). */
const FONTE_TITULO = 58;
const FONTE_LINHA = 40;

/** Bordas rasgadas: máscara SVG irregular (papel arrancado, não retângulo). */
const RASGADO = `url("data:image/svg+xml;utf8,${encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" preserveAspectRatio="none">' +
    '<path d="M2 3 L14 0.8 L27 3 L40 0.6 L55 2.8 L70 0.4 L84 2.6 L98 0.8 ' +
    'L99 8 L97.4 17 L99 29 L97.2 41 L99 54 L97.6 66 L99 79 L97.4 91 L98.6 98 ' +
    'L86 99.2 L72 96.8 L58 99 L43 96.6 L29 99 L15 96.6 L2 98.6 ' +
    'L1 90 L2.6 78 L0.8 65 L2.4 52 L0.6 39 L2.2 26 L0.8 14 Z" fill="black"/></svg>',
)}")`;

/** Papel envelhecido: bege manchado, bordas rasgadas, sombra difusa e −2°. */
const papel: React.CSSProperties = {
  boxSizing: "border-box",
  color: "#241b12",
  backgroundColor: "#e8dcc0",
  backgroundImage: [
    "radial-gradient(ellipse at 18% 12%, rgba(120,92,52,0.16) 0%, rgba(120,92,52,0) 42%)",
    "radial-gradient(ellipse at 82% 78%, rgba(96,72,40,0.18) 0%, rgba(96,72,40,0) 46%)",
    "radial-gradient(ellipse at 60% 30%, rgba(255,249,232,0.55) 0%, rgba(255,249,232,0) 55%)",
    "repeating-linear-gradient(112deg, rgba(150,120,80,0.05) 0 3px, rgba(150,120,80,0) 3px 9px)",
  ].join(", "),
  // Sombra projetada difusa no envelope (o clip/máscara não corta o filtro).
  WebkitMaskImage: RASGADO,
  maskImage: RASGADO,
  WebkitMaskSize: "100% 100%",
  maskSize: "100% 100%",
  WebkitMaskRepeat: "no-repeat",
  maskRepeat: "no-repeat",
  mixBlendMode: "normal",
};

/** Prego no topo: o cartaz está pregado na árvore, não flutuando no vídeo. */
const Prego: React.FC = () => (
  <div
    style={{
      position: "absolute",
      left: "50%",
      top: -11,
      width: 30,
      height: 30,
      marginLeft: -15,
      borderRadius: "50%",
      background:
        "radial-gradient(circle at 34% 30%, #d9d9d9 0%, #8c8c8c 45%, #3b3b3b 100%)",
      boxShadow: "0 4px 8px rgba(0,0,0,0.55), inset 0 -2px 3px rgba(0,0,0,0.45)",
      zIndex: 2,
    }}
  />
);

export const Insercao: React.FC<InsercaoProps> = ({ insercao, frame, fps, tempo = 0 }) => {
  const ini = Math.round(insercao.ini * fps);
  const fim = Math.round(insercao.fim * fps);
  const local = frame - ini;
  const total = fim - ini;
  if (local < 0 || local >= total || total <= 0) return null;

  const entrada = interpolate(local, [0, 14], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: easeOut,
  });
  const saida = interpolate(local, [Math.max(0, total - 12), total], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const opacidade = Math.min(entrada, saida);
  const deslocamento = (1 - entrada) * 150;
  // Leve rotação de −2°: papel de verdade, não HUD de jogo.
  const giro = -2 - 1.5 * (1 - entrada);
  // Entrada com pop: 0,85 → 1,04 → 1 em 8 frames.
  const pop = local < 8 ? interpolate(local, [0, 4, 8], [0.85, 1.04, 1]) : 1;
  const linhas = insercao.linhas ?? [];
  const linhasVisiveis = linhas.filter((_, i) => {
    const tempoLinha = insercao.linhas_tempos?.[i];
    return tempoLinha == null || tempo >= tempoLinha + 0.001;
  });
  const ativa = (i: number): boolean => {
    const tempos = insercao.linhas_tempos ?? [];
    const inicio = tempos[i];
    if (inicio == null || tempo < inicio) return false;
    const seguinte = tempos[i + 1];
    return seguinte == null || tempo < seguinte;
  };

  const larguraPx = Math.min(0.84, insercao.largura ?? 0.46) * 1080;
  const alturaPx = (insercao.altura ?? 0.2) * 1920;
  const margem = larguraPx / 2 + 76;
  const cx = Math.min(1080 - margem, Math.max(margem, (insercao.x ?? 0.5) * 1080));
  const cy = (insercao.y ?? 0.5) * 1920;

  const envelope: React.CSSProperties = {
    position: "absolute",
    left: cx,
    top: cy,
    width: larguraPx,
    minHeight: alturaPx * 0.6,
    opacity: opacidade,
    transform: `translate(-50%, calc(-50% + ${deslocamento}px)) rotate(${giro}deg) scale(${(0.94 + 0.06 * entrada) * pop})`,
    filter: "drop-shadow(0 22px 34px rgba(0,0,0,0.55))",
  };

  const destaque = (i: number, cor: string): React.CSSProperties =>
    ativa(i)
      ? {
          color: cor,
          background:
            "linear-gradient(transparent 62%, rgba(196,140,52,0.35) 62% 94%, transparent 94%)",
        }
      : { color: cor };

  if (insercao.tipo === "bilhete") {
    return (
      <div style={envelope}>
        <Prego />
        <div style={{ ...papel, padding: "40px 34px 34px" }}>
          <div
            style={{
              fontFamily: '"Bradley Hand", "Segoe Print", "Comic Sans MS", cursive',
              fontSize: FONTE_LINHA,
              lineHeight: 1.55,
              wordBreak: "break-word",
              fontWeight: 700,
            }}
          >
            {linhasVisiveis.map((linha, i) => (
              <div key={i} style={destaque(i, "#2c2117")}>
                {linha}
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div style={envelope}>
      <Prego />
      <div style={{ ...papel, padding: "30px 28px 26px" }}>
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", "DejaVu Serif", serif',
            fontWeight: 700,
            fontSize: FONTE_TITULO,
            lineHeight: 1,
            letterSpacing: "1px",
            textTransform: "uppercase",
            fontStretch: "condensed",
            color: "#6b1c12",
            wordBreak: "break-word",
          }}
        >
          {insercao.titulo}
        </div>
        {insercao.subtitulo ? (
          <div
            style={{
              marginTop: 10,
              fontFamily: 'Georgia, "Times New Roman", serif',
              fontSize: 30,
              letterSpacing: "4px",
              textTransform: "uppercase",
              opacity: 0.7,
              wordBreak: "break-word",
            }}
          >
            {insercao.subtitulo}
          </div>
        ) : null}

        {insercao.imagem ? (
          <div style={{ display: "flex", justifyContent: "center", margin: "20px 0 14px" }}>
            <Img
              src={staticFile(insercao.imagem)}
              style={{
                height: 240,
                width: 240,
                objectFit: "contain",
                filter: "sepia(0.45) contrast(1.05) grayscale(0.2)",
              }}
            />
          </div>
        ) : null}

        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: FONTE_LINHA,
            lineHeight: 1.35,
            marginTop: insercao.titulo ? 16 : 0,
            wordBreak: "break-word",
          }}
        >
          {linhasVisiveis.map((linha, i) => (
            <div key={i} style={destaque(i, "#241b12")}>
              {linha}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
