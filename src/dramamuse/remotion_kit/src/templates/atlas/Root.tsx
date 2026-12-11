import React from "react";
import { Composition, type CalculateMetadataFunction } from "remotion";
import { Atlas } from "./Atlas";
import { defaultProps, type AtlasProps } from "./types";

const duracaoDe = (props: AtlasProps): number => {
  if (props.duracao_s && props.duracao_s > 0) return props.duracao_s;
  const cenas = props.cenas ?? [];
  const ultima = cenas[cenas.length - 1];
  return ultima && ultima.fim_s > 0 ? ultima.fim_s : 1;
};

const calcular: CalculateMetadataFunction<AtlasProps> = ({ props }) => {
  const fps = props.fps || 30;
  return {
    durationInFrames: Math.max(1, Math.ceil(duracaoDe(props) * fps)),
    fps,
    width: props.largura || 1080,
    height: props.altura || 1920,
  };
};

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="AtlasT4"
      component={Atlas}
      durationInFrames={90}
      fps={30}
      width={1080}
      height={1920}
      defaultProps={defaultProps}
      calculateMetadata={calcular}
    />
  );
};
