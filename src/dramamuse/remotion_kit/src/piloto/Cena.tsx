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
import { Atmosfera, Brilho } from "./Atmosfera";
import { Camera, calcularCamera } from "./Camera";
import { Insercao } from "./Insercao";
import { Legenda } from "./Legenda";
import { Mascote } from "./Mascote";
import { Particulas } from "./Particulas";
import {
  FATOR_PLANO,
  type Anim,
  type BrilhoCfg,
  type Camada,
  type CenaCfg,
  type EfeitoCfg,
  type Entrada,
  type Estilo,
  type MascoteCfg,
  type Palavra,
  type PlanoCfg,
} from "./types";

type CenaProps = {
  cena: CenaCfg;
  estilo: Estilo;
  palavras: Palavra[];
  /** Cena que abre o vídeo: entra composta, sem pop/fade que amoleça o quadro 0. */
  abertura?: boolean;
};

const W = 1080;
const H = 1920;

type EntradaEstado = { opacidade: number; tx: number; ty: number; escala: number };

const easeOutCubic = Easing.out(Easing.cubic);
const easeOutBack = Easing.out(Easing.back(1.6));

const calcularEntrada = (entrada: Entrada, frame: number): EntradaEstado => {
  const local = Math.max(0, frame);
  const progresso = interpolate(local, [0, 16], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: easeOutBack,
  });
  const linear = interpolate(local, [0, 12], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const inverso = 1 - progresso;
  switch (entrada) {
    case "entra_esq":
      return { opacidade: 1, tx: -1.2 * W * inverso, ty: 0, escala: 1 };
    case "entra_dir":
      return { opacidade: 1, tx: 1.2 * W * inverso, ty: 0, escala: 1 };
    case "cai": {
      const queda = interpolate(local, [0, 20], [0, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
        easing: Easing.out(Easing.bounce),
      });
      return { opacidade: 1, tx: 0, ty: -0.95 * H * (1 - queda), escala: 1 };
    }
    case "pop": {
      const escala = interpolate(local, [0, 4, 8], [0.85, 1.04, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      });
      return { opacidade: 1, tx: 0, ty: 0, escala };
    }
    case "desliza_esq":
      return { opacidade: Math.min(1, linear * 2), tx: -190 * (1 - linear), ty: 0, escala: 1 };
    case "desliza_dir":
      return { opacidade: Math.min(1, linear * 2), tx: 190 * (1 - linear), ty: 0, escala: 1 };
    case "sobe":
      return { opacidade: Math.min(1, linear * 2), tx: 0, ty: 170 * (1 - linear), escala: 1 };
    case "surge":
      // Fundo sempre visível no 1º quadro (um fade de 12 frames abria cada
      // corte num preto lavado). A entrada vira um assentamento de zoom.
      return { opacidade: 1, tx: 0, ty: 0, escala: 1.035 - 0.035 * linear };
    case "nenhuma":
    default:
      return { opacidade: 1, tx: 0, ty: 0, escala: 1 };
  }
};

/** Entrada normalizada: `surge` some para figuras (nunca "fantasma"). */
const entradaDeFigura = (
  entrada: Entrada | undefined,
  plano?: string,
  abertura = false,
): Entrada => {
  // No quadro 0 da abertura, figuras com pop entram já no tamanho final.
  if (abertura && plano !== "fundo_longe" && (!entrada || entrada === "pop" || entrada === "surge")) {
    return "nenhuma";
  }
  if (!entrada) return plano === "fundo_longe" ? "surge" : "pop";
  if (entrada === "surge" && plano !== "fundo_longe") return "pop";
  return entrada;
};

type AnimEstado = { escala: number; rotacao: number; tx: number; ty: number };

const calcularAnim = (anim: Anim, frame: number, fps: number): AnimEstado => {
  const t = frame / fps;
  switch (anim) {
    case "respira":
      return { escala: 1 + 0.015 * (0.5 + 0.5 * Math.sin((t / 3) * Math.PI * 2)), rotacao: 0, tx: 0, ty: 0 };
    case "balanca":
      return { escala: 1, rotacao: 1.5 * Math.sin((t / 2.8) * Math.PI * 2), tx: 0, ty: 0 };
    case "treme":
      return { escala: 1, rotacao: 0, tx: Math.sin(frame * 3.1) * 2, ty: Math.cos(frame * 4.3) * 2 };
    case "flutua":
      return { escala: 1, rotacao: 0, tx: 0, ty: 8 * Math.sin((t / 3) * Math.PI * 2) };
    case "nenhuma":
    default:
      return { escala: 1, rotacao: 0, tx: 0, ty: 0 };
  }
};

const framesDaPalavra = (tempoAbs: number, cenaIni: number, fps: number): number =>
  Math.round((tempoAbs - cenaIni) * fps);

/** PNG ativo da camada: a última troca de pose já ocorrida. */
const srcDaCamada = (camada: Camada, tempo: number): string => {
  const trocas = camada.trocas ?? [];
  let ativo = camada.src;
  for (const troca of trocas) {
    if (tempo + 1e-6 >= troca.em) ativo = troca.src;
  }
  return ativo;
};

const Sombra: React.FC<{ larguraPx: number; alturaPx: number; forte?: boolean }> = ({
  larguraPx,
  alturaPx,
  forte = false,
}) => (
  <div
    style={{
      position: "absolute",
      left: "50%",
      top: "100%",
      width: larguraPx * (forte ? 0.8 : 0.7),
      height: Math.max(6, alturaPx * (forte ? 0.075 : 0.06)),
      transform: "translate(-50%, -50%)",
      borderRadius: "50%",
      background: forte ? "rgba(0,0,0,0.66)" : "rgba(0,0,0,0.45)",
      filter: `blur(${forte ? 12 : 18}px)`,
      pointerEvents: "none",
    }}
  />
);

/** Reflexo no asfalto molhado: a figura espelhada, pálida e desfocada. */
const Reflexo: React.FC<{
  src: string;
  larguraPx: number;
  alturaPx: number;
  espelhar: boolean;
}> = ({ src, larguraPx, alturaPx, espelhar }) => (
  <Img
    src={staticFile(src)}
    style={{
      position: "absolute",
      left: 0,
      top: "100%",
      width: larguraPx,
      height: alturaPx,
      objectFit: "contain",
      objectPosition: "50% 100%",
      transform: `scaleY(-1) scaleX(${espelhar ? -1 : 1})`,
      transformOrigin: "50% 0%",
      opacity: 0.12,
      filter: "blur(6px)",
      pointerEvents: "none",
    }}
  />
);

const pseudoAleatorio = (i: number): number => {
  const s = Math.sin(i * 127.1 + 311.7) * 43758.5453;
  return s - Math.floor(s);
};

const Grama: React.FC<{ cor: string; frame: number; fps: number }> = ({ cor, frame, fps }) => {
  const t = frame / fps;
  const laminas = Array.from({ length: 54 }, (_, i) => {
    const x = (i / 53) * W + (pseudoAleatorio(i) - 0.5) * 18;
    const alturaLamina = 70 + pseudoAleatorio(i + 7) * 110;
    const curva = (pseudoAleatorio(i + 13) - 0.5) * 44 + Math.sin(t * 1.6 + i) * 8;
    const largura = 4 + pseudoAleatorio(i + 21) * 5;
    return { x, alturaLamina, curva, largura };
  });
  return (
    <svg width={W} height={170} viewBox={`0 0 ${W} 170`} style={{ position: "absolute", left: 0, bottom: 0 }}>
      {laminas.map((l, i) => (
        <path
          key={i}
          d={`M ${l.x} 170 Q ${l.x + l.curva * 0.4} ${170 - l.alturaLamina * 0.6} ${l.x + l.curva} ${170 - l.alturaLamina} L ${l.x + l.largura + l.curva} ${170 - l.alturaLamina} Q ${l.x + l.largura + l.curva * 0.4} ${170 - l.alturaLamina * 0.55} ${l.x + l.largura} 170 Z`}
          fill={cor}
        />
      ))}
    </svg>
  );
};

const RastroChicote: React.FC<{
  camada: Camada;
  cameraDx: number;
  cameraDy: number;
  progresso: number;
  opacidade: number;
}> = ({ camada, cameraDx, cameraDy, progresso, opacidade }) => {
  const alturaPx = camada.altura * H;
  const larguraPx = alturaPx * (camada.aspecto ?? 0.45);
  const fator = FATOR_PLANO[camada.plano] ?? 0.6;
  const cx = camada.x * W + cameraDx * fator;
  const baseY = camada.y * H + cameraDy * fator;
  const mao = camada.mao ?? { x: 0.86, y: 0.55 };
  const px = cx - larguraPx / 2 + mao.x * larguraPx;
  const py = baseY - alturaPx + mao.y * alturaPx;
  const comprimento = 620 * Math.max(0, Math.min(1, progresso));
  return (
    <svg
      width={W}
      height={H}
      viewBox={`0 0 ${W} ${H}`}
      style={{ position: "absolute", inset: 0, pointerEvents: "none", opacity: opacidade }}
    >
      <path
        d={`M ${px} ${py} C ${px + 130} ${py - 190} ${px + 380} ${py - 260} ${px + 620} ${py - 300}`}
        fill="none"
        stroke="#ffffff"
        strokeWidth={14}
        strokeLinecap="round"
        strokeDasharray={`${comprimento} 2000`}
        opacity={0.92}
      />
      <path
        d={`M ${px} ${py} C ${px + 130} ${py - 190} ${px + 380} ${py - 260} ${px + 620} ${py - 300}`}
        fill="none"
        stroke="#fff6da"
        strokeWidth={6}
        strokeLinecap="round"
        strokeDasharray={`${comprimento} 2000`}
      />
    </svg>
  );
};

type GlowOlhos = { x: number; y: number; raio: number };

const glowsDosOlhos = (alvo: string, cena: CenaCfg): GlowOlhos[] => {
  const brilho: GlowOlhos[] = [];
  const camada = cena.camadas.find((c) => (c.id ?? c.src) === alvo);
  if (camada) {
    const alturaPx = camada.altura * H;
    const larguraPx = alturaPx * (camada.aspecto ?? 0.45);
    const olhos = camada.olhos ?? { x: 0.5, y: 0.2 };
    const cx = camada.x * W - larguraPx / 2 + olhos.x * larguraPx;
    const cy = camada.y * H - alturaPx + olhos.y * alturaPx;
    const raio = Math.max(10, alturaPx * 0.03);
    brilho.push({ x: cx - raio * 1.6, y: cy, raio }, { x: cx + raio * 1.6, y: cy, raio });
    return brilho;
  }
  if (alvo === "mascote" && cena.mascote) {
    const m = cena.mascote;
    const alturaPx = m.altura * H;
    const larguraPx = alturaPx * (m.aspecto ?? 0.45);
    const cy = m.y * H - alturaPx * 0.85;
    const raio = Math.max(10, alturaPx * 0.03);
    brilho.push(
      { x: m.x * W - larguraPx * 0.12, y: cy, raio },
      { x: m.x * W + larguraPx * 0.12, y: cy, raio },
    );
  }
  return brilho;
};

export const Cena: React.FC<CenaProps> = ({ cena, estilo, palavras, abertura = false }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const frames = Math.max(1, Math.round((cena.fim - cena.ini) * fps));
  const tempo = cena.ini + frame / fps;
  const silhueta = estilo === "silhueta";

  const planos = cena.planos ?? [];
  const indicePlano = planos.reduce(
    (achado, plano, i) => (tempo + 1e-6 >= plano.ini ? i : achado),
    0,
  );
  const plano: PlanoCfg | undefined = planos[indicePlano];
  const planoFrames = plano
    ? Math.max(1, Math.round((plano.fim - plano.ini) * fps))
    : frames;
  const planoFrame = plano
    ? Math.max(0, Math.min(planoFrames - 1, Math.round((tempo - plano.ini) * fps)))
    : frame;

  const efeitos = cena.efeitos ?? [];
  let shakeExtra = 0;
  for (const efeito of efeitos) {
    if (efeito.tipo !== "tremor") continue;
    const dt = tempo - efeito.t;
    if (dt >= 0 && dt <= 0.35) shakeExtra = Math.max(shakeExtra, 10 * (1 - dt / 0.35));
  }

  // Gancho: quadro escuro e, no corte, snap zoom (1,35 → 1,0) no close.
  // Gancho: o 1º quadro já é o close do mascote; snap zoom (1,35 → 1,0) e
  // tremor. Sem tela preta no começo (ela derrubava a retenção).
  const gancho = cena.gancho;
  const ganchoEscuroFrames = gancho ? Math.max(0, Math.round(gancho.escuro_s * fps)) : 0;
  let zoomExtra = 1;
  if (gancho) {
    const k = frame - ganchoEscuroFrames;
    const dur = Math.max(1, gancho.frames);
    if (k >= 0 && k < dur) {
      zoomExtra = gancho.zoom_ini + (gancho.zoom_fim - gancho.zoom_ini) * (k / dur);
      if (gancho.tremor) {
        shakeExtra = Math.max(shakeExtra, 9 * (1 - k / dur));
      }
    }
  }
  const noEscuroDoGancho = gancho != null && frame < ganchoEscuroFrames;

  // Corrida do mascote: tremor leve de câmera durante a cena inteira.
  if (cena.mascote?.pose === "correndo") {
    shakeExtra = Math.max(shakeExtra, 2);
  }

  const camera = calcularCamera(cena.camera, plano, planoFrame, planoFrames, 0, W, H);
  const falando = palavras.some((p) => tempo >= p.ini && tempo <= p.fim);

  const fundoEstilo: React.CSSProperties = {
    position: "absolute",
    left: "-4%",
    top: "-4%",
    width: "108%",
    height: "108%",
    objectFit: "cover",
    transform: `translate(${camera.dx * FATOR_PLANO.fundo_longe}px, ${camera.dy * FATOR_PLANO.fundo_longe}px)`,
  };

  const inicioDaFigura = (item: Camada | MascoteCfg): number => {
    if (item.aparece_em != null) return framesDaPalavra(item.aparece_em, cena.ini, fps);
    const atraso = Math.round((item.atraso_s ?? 0) * fps);
    return atraso >= 0 ? atraso : frames + atraso;
  };

  const estadoComSaida = (item: Camada | MascoteCfg, entrada: Entrada) => {
    const inicio = inicioDaFigura(item);
    if (frame < inicio) return null;
    const local = frame - inicio;
    if (item.sai_em != null) {
      const sai = framesDaPalavra(item.sai_em, cena.ini, fps);
      if (frame >= sai) {
        const localSaida = frame - sai;
        if (localSaida >= 12) return null;
        const estado = calcularEntrada(entrada, 12 - localSaida);
        return { ...estado, escala: Math.max(0.85, estado.escala) };
      }
    }
    return calcularEntrada(entrada, local);
  };

  const renderizarCamada = (camada: Camada, i: number, sobreEscuro: boolean) => {
    const aberturaFigura = abertura && inicioDaFigura(camada) <= 0;
    const entrada = entradaDeFigura(camada.entrada, camada.plano, aberturaFigura);
    const estado = estadoComSaida(camada, entrada);
    if (!estado) return null;
    const anim = calcularAnim(camada.anim, frame - inicioDaFigura(camada), fps);
    const fator = FATOR_PLANO[camada.plano] ?? 0.6;
    const alturaPx = camada.altura * H;
    const larguraPx = alturaPx * (camada.aspecto ?? 1);
    let opacidade = camada.silhueta ? estado.opacidade * 0.85 : estado.opacidade;
    if (sobreEscuro) {
      // Rosto do monstro no fim: opacidade oscilando de 0,85 a 1.
      opacidade *= 0.925 + 0.075 * Math.sin(tempo * 1.7);
    } else if (camada.deitado) {
      opacidade *= 0.85;
    }
    let filtros: string | undefined;
    if (camada.silhueta) {
      filtros = "brightness(0) blur(3px)";
    } else if (silhueta && !sobreEscuro) {
      filtros = "brightness(0)";
    } else if (sobreEscuro) {
      // Tinta escura e azulada, sem o contorno branco de adesivo.
      filtros = "brightness(0.72) sepia(0.5) hue-rotate(175deg) saturate(1.45) contrast(1.05)";
    }
    const mascaraRosto = sobreEscuro
      ? "radial-gradient(ellipse 72% 66% at 50% 46%, #000 60%, transparent 88%)"
      : undefined;
    const srcCamada = srcDaCamada(camada, tempo);
    return (
      <div
        key={`${camada.src}-${i}`}
        style={{
          position: "absolute",
          left: camada.x * W,
          top: camada.y * H,
          height: alturaPx,
          width: larguraPx,
          opacity: opacidade,
          transform: `translate(-50%, -100%) translate(${estado.tx + anim.tx + camera.dx * fator}px, ${estado.ty + anim.ty + camera.dy * fator}px) scale(${estado.escala * anim.escala}) rotate(${anim.rotacao}deg)${camada.deitado ? " perspective(900px) rotateX(62deg)" : ""} scaleX(${camada.espelhar ? -1 : 1})`,
          transformOrigin: "50% 100%",
          filter: filtros,
          mixBlendMode: camada.deitado && !sobreEscuro ? "multiply" : undefined,
          WebkitMaskImage: mascaraRosto,
          maskImage: mascaraRosto,
        }}
      >
        {camada.chao && !camada.deitado ? (
          <Sombra larguraPx={larguraPx} alturaPx={alturaPx} forte={cena.reflexo_chao} />
        ) : null}
        {cena.reflexo_chao && camada.chao && !camada.deitado && !camada.silhueta ? (
          <Reflexo
            src={srcCamada}
            larguraPx={larguraPx}
            alturaPx={alturaPx}
            espelhar={!!camada.espelhar}
          />
        ) : null}
        {sobreEscuro ? (
          // Sombra projetada suave: cópia escurecida, deslocada e com blur,
          // para a caveira não parecer um adesivo colado no fundo.
          <Img
            src={staticFile(srcCamada)}
            style={{
              position: "absolute",
              inset: 0,
              width: "100%",
              height: "100%",
              objectFit: "contain",
              objectPosition: "50% 100%",
              filter: "brightness(0) blur(26px)",
              opacity: 0.55,
              transform: "translate(3%, 5%) scale(1.02)",
              pointerEvents: "none",
            }}
          />
        ) : null}
        <Img
          src={staticFile(srcCamada)}
          style={{ width: "100%", height: "100%", objectFit: "contain", objectPosition: "50% 100%" }}
        />
        {sobreEscuro ? (
          <div
            style={{
              position: "absolute",
              left: "-10%",
              right: "-10%",
              bottom: "-2%",
              height: "55%",
              // Luz de recorte amarelada embaixo (gradiente do poste).
              background:
                "linear-gradient(to top, rgba(255,206,120,0.45) 0%, rgba(255,180,70,0.20) 55%, rgba(255,170,60,0) 100%)",
              filter: "blur(14px)",
              pointerEvents: "none",
            }}
          />
        ) : null}
      </div>
    );
  };

  const renderizarMascote = () => {
    if (!cena.mascote) return null;
    const m = cena.mascote;
    const alturaPx = m.altura * H;
    const larguraPx = alturaPx * (m.aspecto ?? 220 / 320);
    const entrada = entradaDeFigura(m.entrada, "meio", abertura && inicioDaFigura(m) <= 0);
    const estado = estadoComSaida(m, entrada);
    if (!estado) return null;
    // Lanterna em cena de tensão: o feixe pisca e o mascote treme de leve.
    const pisca = cena.lanterna_tensao
      ? 0.55 + 0.45 * Math.abs(Math.sin(frame * 0.9) * Math.sin(frame * 2.7))
      : 1;
    const tremorLanterna = cena.lanterna_tensao ? Math.sin(frame * 2.3) * 1.5 : 0;
    const dirLuz = m.olhando === "esq" ? -1 : 1;
    return (
      <div
        key="mascote"
        style={{
          position: "absolute",
          left: m.x * W,
          top: m.y * H,
          height: alturaPx,
          width: larguraPx,
          opacity: estado.opacidade,
          transform: `translate(-50%, -100%) translate(${estado.tx + camera.dx * FATOR_PLANO.meio + tremorLanterna}px, ${estado.ty + camera.dy * FATOR_PLANO.meio}px) scale(${estado.escala})`,
          transformOrigin: "50% 100%",
        }}
      >
        {cena.lanterna_tensao ? (
          <div
            style={{
              position: "absolute",
              left: dirLuz > 0 ? "55%" : "-75%",
              top: "42%",
              width: "130%",
              height: "38%",
              background: `radial-gradient(ellipse at ${dirLuz > 0 ? 0 : 100}% 50%, rgba(255,214,120,${0.5 * pisca}) 0%, rgba(255,190,80,0) 70%)`,
              filter: "blur(10px)",
              pointerEvents: "none",
            }}
          />
        ) : null}
        {m.chao !== false ? (
          <Sombra larguraPx={larguraPx} alturaPx={alturaPx} forte={cena.reflexo_chao} />
        ) : null}
        {cena.reflexo_chao && m.chao !== false ? (
          <Reflexo
            src={m.src}
            larguraPx={larguraPx}
            alturaPx={alturaPx}
            espelhar={!!m.espelhar}
          />
        ) : null}
        <Mascote
          src={m.src}
          expressao={m.expressao}
          pose={m.pose}
          olhando={m.olhando}
          espelhar={m.espelhar}
        />
      </div>
    );
  };

  const camadaDoAlvo = (alvo: string | null): Camada | undefined =>
    alvo ? cena.camadas.find((c) => (c.id ?? c.src) === alvo) : undefined;

  // A perspectiva deitada comprime o objeto na base do palco. No plano
  // dedicado, mostre a pista de cima, sem o corpo dos personagens à frente.
  const alvo = camadaDoAlvo(plano?.alvo ?? null);
  const pista = alvo?.deitado && !silhueta && tempo >= (alvo.aparece_em ?? 0)
    ? alvo : undefined;
  const progresso = planoFrame / Math.max(1, planoFrames - 1);

  type Item = { z: number; ordem: number; node: React.ReactNode };
  const itens: Item[] = [];
  cena.camadas.forEach((camada, i) => {
    if (pista || camada.sobre_escuro) return;
    itens.push({ z: camada.z ?? 0, ordem: i, node: renderizarCamada(camada, i, false) });
  });
  if (!pista && cena.mascote) {
    itens.push({ z: cena.mascote.z ?? 0, ordem: itens.length, node: renderizarMascote() });
  }
  itens.sort((a, b) => a.z - b.z || a.ordem - b.ordem);

  const olhosSilhueta = silhueta
    ? cena.camadas.filter((camada) => camada.olhos_brilham)
    : [];

  const brilhoDosOlhos = (brilho: BrilhoCfg) => <Brilho brilho={brilho} />;

  const pulsos = efeitos.filter((e) => e.tipo === "pulsa_olhos");
  const rastros = efeitos.filter((e) => e.tipo === "rastro_chicote");
  const flashes = efeitos.filter((e) => e.tipo === "flash");

  const progressoTransicao = Math.min(1, Math.max(0, frame / 8));
  const whip = cena.transicao === "whip_esq" || cena.transicao === "whip_dir";
  const deslocamento =
    cena.transicao === "whip_dir"
      ? W * (1 - Easing.out(Easing.cubic)(progressoTransicao))
      : -W * (1 - Easing.out(Easing.cubic)(progressoTransicao));

  const glows: React.ReactNode[] = [];
  for (const efeito of pulsos) {
    const dt = tempo - efeito.t;
    if (dt < 0 || dt > 1.2) continue;
    const pulso = Math.max(0, Math.sin((dt / 0.2) * Math.PI));
    const envelope = interpolate(dt, [0, 0.08, 1.0, 1.2], [0, 1, 1, 0], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });
    glowsDosOlhos(efeito.alvo ?? "", cena).forEach((g, i) => {
      glows.push(
        <div
          key={`pulso-${efeito.t}-${i}`}
          style={{
            position: "absolute",
            left: g.x,
            top: g.y,
            width: g.raio * 2.6,
            height: g.raio * 2.6,
            transform: "translate(-50%, -50%)",
            borderRadius: "50%",
            background:
              "radial-gradient(circle, rgba(255,228,92,0.95) 0%, rgba(255,196,40,0.55) 40%, rgba(255,180,0,0) 72%)",
            opacity: pulso * envelope,
            mixBlendMode: "screen",
          }}
        />,
      );
    });
  }

  return (
    <AbsoluteFill style={{ overflow: "hidden" }}>
      <div
        style={{
          position: "absolute",
          inset: 0,
          transform: whip ? `translateX(${deslocamento}px)` : undefined,
          filter: whip
            ? `blur(${Math.sin(Math.PI * progressoTransicao) * 40}px)`
            : undefined,
        }}
      >
        {silhueta && (
          <AbsoluteFill
            style={{
              background:
                "linear-gradient(to bottom, #2a0f0a 0%, #6b2610 35%, #ff7a1a 55%, #ffb45c 65%, #ffcf8a 100%)",
            }}
          />
        )}

        <Camera camera={cena.camera} plano={plano} frame={planoFrame} frames={planoFrames} shakeExtra={shakeExtra} zoomExtra={zoomExtra}>
          <div
            style={{
              position: "absolute",
              inset: 0,
              filter: silhueta ? "brightness(0)" : undefined,
            }}
          >
            {silhueta ? (
              <div
                style={{
                  position: "absolute",
                  left: 0,
                  top: 0,
                  width: "100%",
                  height: "65%",
                  overflow: "hidden",
                  opacity: 0.85,
                }}
              >
                <div style={{ position: "absolute", left: 0, top: 0, width: W, height: H }}>
                  <Img src={staticFile(cena.fundo)} style={{ ...fundoEstilo, height: H * 1.08 }} />
                </div>
              </div>
            ) : (
              <Img src={staticFile(cena.fundo)} style={fundoEstilo} />
            )}

            {cena.brilho ? (
              // O brilho vive no espaço da imagem de fundo: acompanha zoom/pan
              // e nunca fica por cima de uma figura.
              <div style={{ position: "absolute", inset: 0, zIndex: 0 }}>
                <Brilho brilho={cena.brilho} />
              </div>
            ) : null}

            {itens.map((item) => item.node)}

            {olhosSilhueta.map((camada, i) => {
              const olhos = camada.olhos ?? { x: 0.5, y: 0.2 };
              const alturaPx = camada.altura * H;
              const larguraPx = alturaPx * (camada.aspecto ?? 0.45);
              const fator = FATOR_PLANO[camada.plano] ?? 0.6;
              const px = camada.x * W + (olhos.x - 0.5) * larguraPx + camera.dx * fator;
              const py = camada.y * H - alturaPx * (1 - olhos.y) + camera.dy * fator;
              return (
                <div key={`olhos-${camada.src}-${i}`} style={{ position: "absolute", inset: 0 }}>
                  {brilhoDosOlhos({
                    x: px / W,
                    y: py / H,
                    cor: "#ffd23b",
                    raio: Math.max(0.012, camada.altura * 0.04),
                    pisca: false,
                  })}
                </div>
              );
            })}

            {cena.grama_frente ? (
              <Grama cor={cena.cor_grama ?? "#1f3324"} frame={frame} fps={fps} />
            ) : null}

            {rastros.map((efeito, i) => {
              const dt = tempo - efeito.t;
              if (dt < 0 || dt > 11 / 30) return null;
              const camada = camadaDoAlvo(efeito.alvo);
              if (!camada) return null;
              const progresso = Math.min(1, dt / (5 / 30));
              const opacidade = dt <= 5 / 30 ? 1 : 1 - (dt - 5 / 30) / (6 / 30);
              return (
                <RastroChicote
                  key={`rastro-${efeito.t}-${i}`}
                  camada={camada}
                  cameraDx={camera.dx}
                  cameraDy={camera.dy}
                  progresso={progresso}
                  opacidade={Math.max(0, opacidade)}
                />
              );
            })}

            <div style={{ position: "absolute", inset: 0, zIndex: 4 }}>
              <Particulas tipo={cena.particulas} semente={`${cena.id}-part`} silhueta={silhueta} />
            </div>

            {glows}

            {cena.vinheta_fecha ? (
              <div
                style={{
                  position: "absolute",
                  inset: 0,
                  background:
                    "radial-gradient(ellipse at 50% 46%, rgba(0,0,0,0.30) 0%, rgba(0,0,0,0.68) 68%, rgba(0,0,0,0.55) 100%)",
                  opacity: interpolate(frame, [0, Math.round(fps)], [0, 1], {
                    extrapolateLeft: "clamp",
                    extrapolateRight: "clamp",
                  }),
                }}
              />
            ) : null}

            {cena.camadas.map((camada, i) =>
              camada.sobre_escuro ? renderizarCamada(camada, i, true) : null,
            )}

            {cena.chuva_no_fim ? (
              <div style={{ position: "absolute", inset: 0, zIndex: 6 }}>
                <Particulas tipo="chuva" semente={`${cena.id}-chuva-fim`} silhueta={false} />
              </div>
            ) : null}
          </div>
        </Camera>
      </div>

      {pista ? (
        <AbsoluteFill style={{
          alignItems: "center", justifyContent: "center",
          background: "radial-gradient(ellipse at center, rgba(30,21,16,0.22), rgba(10,7,4,0.76))",
        }}>
          <Img src={staticFile(pista.src)} style={{
            width: "66%", height: "48%", objectFit: "contain",
            transform: `perspective(1800px) rotateX(16deg) rotate(-9deg) scale(${0.95 + 0.08 * progresso})`,
            filter: "drop-shadow(0 14px 18px rgba(0,0,0,0.48))",
          }} />
        </AbsoluteFill>
      ) : null}

      {cena.insercao ? (
        <AbsoluteFill style={{ zIndex: 6 }}>
          <Insercao insercao={cena.insercao} frame={frame} fps={fps} tempo={tempo - cena.ini} />
        </AbsoluteFill>
      ) : null}

      <div style={{ position: "absolute", inset: 0, zIndex: 7 }}>
        <Legenda palavras={palavras} cena={cena} tempo={tempo} fps={fps} />
      </div>

      <div style={{ position: "absolute", inset: 0, zIndex: 8 }}>
        <Atmosfera />
      </div>

      {(() => {
        // Flashes usam o MÁXIMO, nunca a soma; 2 frames a 70% + 6 de queda.
        const opacidadeFlash = (dt: number): number => {
          if (dt < 0 || dt >= 8 / fps) return 0;
          if (dt <= 2 / fps) return 0.7;
          return 0.7 * (1 - (dt - 2 / fps) / (6 / fps));
        };
        let flash = cena.transicao === "flash" ? opacidadeFlash(frame / fps) : 0;
        for (const efeito of flashes) {
          flash = Math.max(flash, opacidadeFlash(tempo - efeito.t));
        }
        if (flash <= 0) return null;
        return (
          <AbsoluteFill
            style={{ backgroundColor: "#ffffff", opacity: flash, pointerEvents: "none", zIndex: 9 }}
          />
        );
      })()}

      {cena.transicao === "preto" ? (
        <AbsoluteFill
          style={{
            backgroundColor: "#000000",
            opacity: interpolate(frame, [0, 6], [1, 0], {
              extrapolateLeft: "clamp",
              extrapolateRight: "clamp",
            }),
            pointerEvents: "none",
            zIndex: 9,
          }}
        />
      ) : null}

      {noEscuroDoGancho ? (
        // Preto chapado: o 1º quadro e o último (loop) são idênticos.
        <AbsoluteFill
          style={{ backgroundColor: "#000000", pointerEvents: "none", zIndex: 10 }}
        />
      ) : null}
    </AbsoluteFill>
  );
};
