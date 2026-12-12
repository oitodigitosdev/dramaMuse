import React from "react";
import { AbsoluteFill, Easing, useVideoConfig } from "remotion";
import type { CameraCfg, PlanoCfg } from "./types";

export type CameraMotion = {
  zoom: number;
  tx: number;
  ty: number;
  dx: number;
  dy: number;
  shakeX: number;
  shakeY: number;
};

const ease = Easing.inOut(Easing.sin);

/**
 * Movimento do plano atual. O Python já mandou `zoom_ini`/`zoom_fim` e
 * `foco_*_ini`/`foco_*_fim`; aqui só interpolamos. O punch de 4% no corte, o
 * tremor e o parallax ficam dentro da margem reservada pelo enquadramento.
 */
export const calcularCamera = (
  camera: CameraCfg,
  plano: PlanoCfg | undefined,
  frame: number,
  frames: number,
  shakeExtra = 0,
  width = 1080,
  height = 1920,
  zoomExtra = 1,
): CameraMotion => {
  const dur = Math.max(1, frames - 1);
  const t = Math.min(1, Math.max(0, frame / dur));
  const mov = plano?.mov ?? camera.mov;
  const nitido = plano?.enquadramento === "close" || plano?.enquadramento === "detalhe";
  const forca = (camera.intensidade ?? 0.5) * (nitido ? 0.4 : 1);

  const zoomIni = plano?.zoom_ini ?? plano?.zoom ?? 1;
  const zoomFim = plano?.zoom_fim ?? zoomIni;
  const fxIni = plano?.foco_x_ini ?? plano?.foco_x ?? 0.5;
  const fxFim = plano?.foco_x_fim ?? plano?.foco_x ?? 0.5;
  const fyIni = plano?.foco_y_ini ?? plano?.foco_y ?? 0.4;
  const fyFim = plano?.foco_y_fim ?? plano?.foco_y ?? 0.4;
  const e = ease(t);

  let zoom = zoomIni + (zoomFim - zoomIni) * e;
  const focoX = fxIni + (fxFim - fxIni) * e;
  const focoY = fyIni + (fyFim - fyIni) * e;

  // Corte seco com vida: punch de 4% que assenta em 3 frames (margem reservada).
  if (frame < 3) zoom *= 1 + 0.04 * (1 - frame / 3);
  zoom *= zoomExtra;

  // Parallax curto das camadas (o fundo usa 0,3 disso). Margem já reservada.
  let dx = 0;
  if (mov === "pan_esq") dx = (0.5 - e) * 36 * forca;
  if (mov === "pan_dir") dx = (e - 0.5) * 36 * forca;
  const dy = Math.sin((t * Math.PI * 2) / 3.2) * 2.2 * forca;

  let shakeX = 0;
  let shakeY = 0;
  const ampTremor = mov === "tremor" ? 3 + forca * 8 : 0;
  if (ampTremor > 0) {
    shakeX = (Math.sin(frame * 2.7) + Math.sin(frame * 7.3) * 0.45) * ampTremor * 0.5;
    shakeY = (Math.cos(frame * 3.1) + Math.sin(frame * 5.7) * 0.4) * ampTremor * 0.5;
  }
  if (shakeExtra > 0) {
    shakeX += Math.sin(frame * 3.7) * shakeExtra;
    shakeY += Math.cos(frame * 4.9) * shakeExtra;
  }

  // O foco cai no centro horizontal e em 40% da altura da janela.
  const tx = (0.5 - focoX * zoom) * width;
  const ty = (0.4 - focoY * zoom) * height;

  return { zoom, tx, ty, dx, dy, shakeX, shakeY };
};

type CameraProps = {
  camera: CameraCfg;
  plano?: PlanoCfg;
  frame: number;
  frames: number;
  shakeExtra?: number;
  /** Multiplicador de zoom do gancho (snap 1,35 → 1,0). */
  zoomExtra?: number;
  children: React.ReactNode;
};

/** Enquadra o plano (zoom/foco) e aplica tremor. O parallax é por camada. */
export const Camera: React.FC<CameraProps> = ({
  camera,
  plano,
  frame,
  frames,
  shakeExtra = 0,
  zoomExtra = 1,
  children,
}) => {
  const { width, height } = useVideoConfig();
  const { zoom, tx, ty, shakeX, shakeY } = calcularCamera(
    camera,
    plano,
    frame,
    frames,
    shakeExtra,
    width,
    height,
    zoomExtra,
  );
  return (
    <AbsoluteFill
      style={{
        transform: `translate(${shakeX + tx}px, ${shakeY + ty}px) scale(${zoom})`,
        transformOrigin: "0 0",
        overflow: "hidden",
      }}
    >
      {children}
    </AbsoluteFill>
  );
};
