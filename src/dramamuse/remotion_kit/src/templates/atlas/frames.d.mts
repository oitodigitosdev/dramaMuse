import type { CenaAtlas } from "./types";

export function intervalosDasCenas(
  cenas: CenaAtlas[],
  fps: number,
  total: number,
): { inicio: number; duracao: number }[];
