import React from "react";
import {AbsoluteFill, Img, interpolate, staticFile, useCurrentFrame, useVideoConfig} from "remotion";
import {Legenda} from "./Legenda";
import type {PilotoProps} from "./types";

type Props = {episodio: PilotoProps; elenco: NonNullable<PilotoProps["elenco"]>};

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
  if (tempo >= dur) {
    if (duelo) return null;
    const indice = figuras.findIndex(({cena}) => {
      const c = episodio.cenas[cena];
      return tempo >= c.ini && tempo < Math.min(c.fim, c.ini + 2.4);
    });
    if (indice < 0) return null;
    const figura = figuras[indice];
    const cena = episodio.cenas[figura.cena];
    const fim = Math.min(cena.fim, cena.ini + 2.4);
    return (
      <div style={{...fonte, position: "absolute", top: (cena.legenda?.y ?? 0.86) > 0.5 ? 240 : 1420,
        left: 82, background: "#151317ed", borderLeft: "10px solid #d64033", padding: "18px 30px",
        fontSize: Math.min(51, 1050 / figura.nome.length), opacity: Math.min(1, (fim - tempo) * 5)}}>
        <span style={{color: "#ffb851", marginRight: 22}}>{indice + 1} / 5</span>{figura.nome}
      </div>
    );
  }
  const progresso = tempo / dur;
  return (
    <AbsoluteFill style={{...fonte, background: "radial-gradient(ellipse at 50% 48%, #653126, #161217 67%, #06070a)"}}>
      <div style={{position: "absolute", width: "100%", top: 240, fontSize: 62, letterSpacing: 6}}>
        {duelo ? "WHO WINS?" : "FIVE LEGENDS"}
      </div>
      {figuras.map(({nome, src}, i) => {
        const x = duelo ? 275 + 530 * i : i < 3 ? 215 + i * 325 : 365 + (i - 3) * 350;
        const y = duelo ? 448 : i < 3 ? 400 : 935;
        const escala = interpolate(progresso, [0, 1], [0.96, 1.035]);
        return (
          <div key={src} style={{position: "absolute", left: x, top: y, width: duelo ? 460 : 300,
            transform: "translateX(-50%)"}}>
            <Img src={staticFile(src)} style={{width: "100%", height: duelo ? 740 : 390,
              objectFit: "contain", transform: "scale(" + escala + ")", filter: "drop-shadow(0 10px 18px #090604)"}} />
            <div style={{marginTop: 22, fontSize: duelo ? 51 : 38, lineHeight: 1.08, overflowWrap: "anywhere"}}>{nome}</div>
          </div>
        );
      })}
      {duelo ? <div style={{position: "absolute", top: 803, left: 450, width: 180, fontSize: 95,
        color: "#ffba5c", fontStyle: "italic", WebkitTextStroke: "3px #2c100a"}}>VS</div> : null}
      <Legenda palavras={episodio.palavras} cena={{...primeira, legenda: {...primeira.legenda, y: 0.86}}} tempo={tempo} fps={fps}/>
    </AbsoluteFill>
  );
};
