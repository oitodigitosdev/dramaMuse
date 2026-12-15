import React from "react";
import {Easing, interpolate, useCurrentFrame, useVideoConfig} from "remotion";
import type {PilotoProps} from "./types";

type Props = {episodio: PilotoProps; elenco: NonNullable<PilotoProps["elenco"]>};

/** Instante narrado em que a criatura é apresentada na cena dela. */
const apresentacao = (
  episodio: PilotoProps,
  figura: NonNullable<PilotoProps["elenco"]>["figuras"][number],
): number => {
  const cena = episodio.cenas[figura.cena];
  if (!cena) return 0;
  const camada = cena.camadas.find((c) => c.src === figura.src || c.id === figura.src);
  const aparece = camada?.aparece_em ?? cena.ini + (camada?.atraso_s ?? 0);
  if (aparece != null) return Math.max(cena.ini, aparece);
  return cena.ini;
};

const clamp = {extrapolateLeft: "clamp", extrapolateRight: "clamp"} as const;

export const Elenco: React.FC<Props> = ({episodio, elenco}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const tempo = frame / fps;
  const {figuras, formato} = elenco;
  const duelo = formato === "duelo";
  const primeira = episodio.cenas[0];
  const dur = Math.min(2.8, primeira.fim);
  const fonte: React.CSSProperties = {
    fontFamily: "Arial, sans-serif", fontWeight: 900, textTransform: "uppercase",
    color: "#ffe7b3", textAlign: "center", textShadow: "0 4px 10px #040403",
  };
  const tempos = figuras.map((figura) => apresentacao(episodio, figura));

  if (tempo >= dur) {
    if (duelo) return null;
    const indice = figuras.findIndex((_, i) => {
      const cena = episodio.cenas[figuras[i].cena];
      if (!cena) return false;
      const ini = tempos[i];
      const fim = Math.min(cena.fim, ini + 2.4);
      return tempo >= ini && tempo < fim;
    });
    if (indice < 0) return null;
    const figura = figuras[indice];
    const cena = episodio.cenas[figura.cena];
    const ini = tempos[indice];
    const fim = Math.min(cena.fim, ini + 2.4);
    const entrada = interpolate(tempo, [ini, ini + 0.18], [0, 1], {...clamp, easing: Easing.out(Easing.cubic)});
    return (
      <div style={{...fonte, position: "absolute", top: (cena.legenda?.y ?? 0.86) > 0.5 ? 240 : 1420,
        left: 82, background: "#151317ed", borderLeft: "10px solid #d64033", padding: "18px 30px",
        fontSize: Math.min(51, 1050 / figura.nome.length),
        opacity: entrada * Math.min(1, (fim - tempo) * 5),
        transform: `translateY(${(1 - entrada) * 14}px)`}}>
        <span style={{color: "#ffb851", marginRight: 22}}>{indice + 1} / 5</span>{figura.nome}
      </div>
    );
  }

  // A própria cena mantém o movimento e a legenda sob a chamada.
  const saida = interpolate(tempo, [dur * 0.78, dur], [1, 0], clamp);
  const avancar = interpolate(tempo, [0, dur], [0.3, 1], {...clamp, easing: Easing.out(Easing.cubic)});
  return (
    <div style={{...fonte, position: "absolute", top: (primeira.legenda?.y ?? 0.86) > 0.5 ? 216 : 1350,
      left: 82, opacity: saida, background: "#100f12ef", padding: "20px 32px 24px",
      fontSize: 52, letterSpacing: 4}}>
      {duelo ? "WHO WINS?" : "FIVE LEGENDS"}
      <div style={{position: "absolute", bottom: 0, left: 0, height: 7, width: "100%",
        background: "#d64033", transformOrigin: "left", transform: `scaleX(${avancar})`}} />
    </div>
  );
};
