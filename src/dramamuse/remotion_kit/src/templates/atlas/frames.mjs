export const intervalosDasCenas = (cenas, fps, total) => {
  const limites = [...cenas.map((cena) => Math.round(cena.inicio_s * fps)), total];
  return cenas.map((_, i) => ({
    inicio: limites[i],
    duracao: limites[i + 1] - limites[i],
  }));
};
