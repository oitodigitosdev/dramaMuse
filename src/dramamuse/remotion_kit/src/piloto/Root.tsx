import React from "react";
import { Composition, type CalculateMetadataFunction } from "remotion";
import { PilotoRecortes } from "./PilotoRecortes";
import { defaultProps, type PilotoProps } from "./types";

const calcular: CalculateMetadataFunction<PilotoProps> = ({ props }) => {
  const fps = props.fps || 30;
  return {
    durationInFrames: Math.max(1, Math.ceil(props.duracao_s * fps)),
    fps,
    width: props.largura || 1080,
    height: props.altura || 1920,
  };
};

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="PilotoRecortes"
      component={PilotoRecortes}
      durationInFrames={450}
      fps={30}
      width={1080}
      height={1920}
      defaultProps={defaultProps}
      calculateMetadata={calcular}
    />
  );
};
