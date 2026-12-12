export const FPS = 30;

// Cada limite indica o primeiro quadro no tempo da cena ou depois dele.
export const quadroNoLimite = (segundos: number, fps: number): number =>
  Math.ceil(segundos * fps);
