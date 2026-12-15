import React from "react";
import { AbsoluteFill, Audio, Freeze, Sequence, staticFile, useVideoConfig } from "remotion";
import { Cena } from "./Cena";
import { Elenco } from "./Elenco";
import { Roleta } from "./Roleta";
import type { CenaCfg, PilotoProps } from "./types";

const FRAMES_WHIP = 8;

const ehWhip = (cena: CenaCfg | undefined): boolean =>
  cena?.transicao === "whip_esq" || cena?.transicao === "whip_dir";

export const PilotoRecortes: React.FC<PilotoProps> = (props) => {
  const { fps, durationInFrames } = useVideoConfig();
  const estilo = props.estilo ?? "recortes";
  const cenas = props.cenas ?? [];
  const total = durationInFrames || Math.max(1, Math.ceil((props.duracao_s ?? 1) * fps));

  const naTela = (cena: CenaCfg): CenaCfg => {
    if (!props.roleta || cena.ini >= props.roleta.fim) return cena;
    const fim = props.roleta.fim;
    return {
      ...cena,
      insercao: cena.insercao?.tipo === "ficha" ? null : cena.insercao,
      camadas: cena.camadas.map((c) => c.papel === "monstro" || c.id === props.roleta?.asset
        ? {...c, aparece_em: Math.max(fim, c.aparece_em ?? 0)} : c),
    };
  };
  const cenaLoop = cenas[0] && naTela(cenas[0]);
  const loopS = cenas[cenas.length - 1]?.loop_s ?? 0;
  const loopFrames = Math.max(0, Math.round(loopS * fps));
  const loopFrame = props.loop?.frame ?? 0;
  const loopCena: CenaCfg | null =
    cenaLoop && loopFrames > 0
      ? { ...cenaLoop, ini: cenaLoop.ini, fim: cenaLoop.ini + loopS }
      : null;

  return (
    <AbsoluteFill style={{ backgroundColor: "#000000" }}>
      {props.audio ? <Audio src={staticFile(props.audio)} /> : null}

      {cenas.map((cena, i) => {
        const from = Math.round(cena.ini * fps);
        const fim = Math.round(cena.fim * fps);
        const duracao = fim - from;
        if (duracao <= 0) return null;
        // A cena anterior ganha 8 frames extras para misturar no whip.
        const extra = ehWhip(cenas[i + 1]) ? FRAMES_WHIP : 0;
        const jaRevelada = i === 0 && (props.roleta || props.elenco) && cena.insercao?.tipo === "ficha";
        return (
          <Sequence key={cena.id ?? i} from={from} durationInFrames={duracao + extra} name={cena.id ?? `cena-${i}`}>
            <Cena cena={naTela(jaRevelada ? { ...cena, insercao: null } : cena)} estilo={estilo} palavras={props.palavras ?? []} abertura={i === 0} />
          </Sequence>
        );
      })}

      {props.elenco ? <Elenco episodio={props} elenco={props.elenco} /> : null}

      {props.roleta ? (
        <Sequence
          from={0}
          durationInFrames={Math.max(1, Math.round(props.roleta.fim * fps))}
          name="roleta-t5"
        >
          <Roleta roleta={props.roleta} episodio={props} />
        </Sequence>
      ) : null}

      {loopCena ? (
        // Loop exato: os últimos `loop_s` congelam o 1º quadro do vídeo (o close
        // do mascote no zoom 1,35), emendando imagem e assobio no começo.
        <Sequence
          from={Math.max(0, total - loopFrames)}
          durationInFrames={loopFrames}
          name="loop-final"
        >
          <Freeze frame={loopFrame}>
            <Cena cena={{ ...loopCena, transicao: "corte" }} estilo={estilo} palavras={props.palavras ?? []} abertura />
            {props.elenco ? <Elenco episodio={props} elenco={props.elenco} /> : null}
            {props.roleta ? <Roleta roleta={props.roleta} episodio={props} /> : null}
          </Freeze>
        </Sequence>
      ) : null}
    </AbsoluteFill>
  );
};
