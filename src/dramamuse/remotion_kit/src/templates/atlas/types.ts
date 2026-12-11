// Contrato de props do template T4 "atlas" (Short de 60-90 s).
// Compartilhado com o JSON gerado por scripts/piloto_atlas.py.
// Todos os tempos sao em segundos absolutos (0 = inicio do video).

export type OrientacaoBandeira = "h" | "v";

export type Bandeira = {
  /** 2 a 3 cores em "#rrggbb"; nenhuma imagem de bandeira real. */
  faixas: string[];
  orientacao: OrientacaoBandeira;
};

export type Silhueta = {
  /** PNG em `public/` (ex.: `atlas/img/tiktik.png`). */
  imagem: string;
  /** Centro horizontal da base, em fracao da largura (0..1). */
  x: number;
  /** Altura em fracao da altura do quadro (0..1). */
  altura: number;
};

export type TipoCena = "abertura" | "sinal" | "lenda" | "ordem" | "fecho";

export type CenaAtlas = {
  inicio_s: number;
  fim_s: number;
  tipo: TipoCena;
  /** Indices em `silhuetas`; vazio tambem e valido. */
  silhuetas: number[];
};

export type PalavraAtlas = {
  palavra: string;
  inicio_s: number;
  fim_s: number;
};

export type AtlasProps = {
  pais: string;
  /** Nome na abertura com o artigo do roteiro (ex.: "THE PHILIPPINES"); padrao = `pais`. */
  pais_exibicao?: string;
  bandeira: Bandeira;
  /** O som (ou a visao) que dispara a lenda. */
  sinal: string;
  /** A ordem final, sempre em CAIXA ALTA. */
  ordem: string;
  /** MP3 da narracao em `public/` (ex.: `atlas/narracao.mp3`). */
  narracao_mp3: string;
  palavras: PalavraAtlas[];
  silhuetas: Silhueta[];
  cenas: CenaAtlas[];
  /** Duracao total; o Python manda sempre, o kit tem fallback pela ultima cena. */
  duracao_s?: number;
  fps?: number;
  largura?: number;
  altura?: number;
};

export const defaultProps: AtlasProps = {
  pais: "Philippines",
  pais_exibicao: "THE PHILIPPINES",
  bandeira: { faixas: ["#0038a8", "#ce1126"], orientacao: "h" },
  sinal: "the tik-tik call",
  ordem: "RUN AND NEVER LOOK BACK",
  narracao_mp3: "atlas/narracao.mp3",
  palavras: [
    { palavra: "In", inicio_s: 0, fim_s: 0.4 },
    { palavra: "the", inicio_s: 0.4, fim_s: 0.8 },
    { palavra: "Philippines", inicio_s: 0.8, fim_s: 1.6 },
  ],
  silhuetas: [],
  cenas: [{ inicio_s: 0, fim_s: 3, tipo: "abertura", silhuetas: [] }],
  duracao_s: 3,
};
