import React from "react";
import { Composition, type CalculateMetadataFunction } from "remotion";
import { Ficha } from "./Ficha";
import { FPS, quadroNoLimite } from "./tempo";
import { defaultProps, type FichaProps } from "./types";

const calcular: CalculateMetadataFunction<FichaProps> = ({ props }) => {
  const fim = (props.cenas ?? []).reduce(
    (maior, cena) => Math.max(maior, cena.fim_s),
    0,
  );
  const duracao = fim > 0 ? fim : 60;
  return {
    durationInFrames: Math.max(1, quadroNoLimite(duracao, FPS)),
    fps: FPS,
    width: 1080,
    height: 1920,
  };
};

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="Ficha"
      component={Ficha}
      durationInFrames={1800}
      fps={FPS}
      width={1080}
      height={1920}
      defaultProps={defaultProps}
      calculateMetadata={calcular}
    />
  );
};
