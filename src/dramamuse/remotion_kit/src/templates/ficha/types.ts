// Contrato de props do template T3 "ficha" (monster files).
// O lado Python gera este JSON; todos os tempos são segundos absolutos.

export type TipoCena = "abertura" | "ficha" | "sinais" | "regra" | "pergunta";

export type Criatura = {
  nome: string;
  origem: string;
  /** Nível de ameaça de 1 a 5. */
  ameaca: number;
  /** Aparência e sinais de que está perto. */
  linhas: string[];
};

export type Palavra = {
  palavra: string;
  inicio_s: number;
  fim_s: number;
};

export type CenaFicha = {
  inicio_s: number;
  fim_s: number;
  tipo: TipoCena;
  /** Fundo ilustrado da cena; ausente em props antigos. */
  fundo?: string;
};

export type FichaProps = {
  titulo: string;
  criatura: Criatura;
  regra: string;
  pergunta: string;
  /** Caminho relativo ao `public/` do kit. */
  narracao_mp3: string;
  palavras: Palavra[];
  imagens: {
    criatura: string;
    fundo: string;
    /** Fundos ilustrados distintos, um por cena. */
    fundos?: string[];
  };
  cenas: CenaFicha[];
};

export const CENAS_VALIDAS: TipoCena[] = [
  "abertura",
  "ficha",
  "sinais",
  "regra",
  "pergunta",
];

const palavrasExemplo: Palavra[] = [
  { palavra: "Would", inicio_s: 0.1, fim_s: 0.4 },
  { palavra: "you", inicio_s: 0.4, fim_s: 0.6 },
  { palavra: "survive", inicio_s: 0.6, fim_s: 1.1 },
];

// Props de exemplo para abrir no Studio sem --props.
export const defaultProps: FichaProps = {
  titulo: "The Bunyip of the Murray River",
  criatura: {
    nome: "The Bunyip",
    origem: "The deep waterholes of the Murray River",
    ameaca: 4,
    linhas: [
      "Huge and dark, with fur like wet bark",
      "A horse-like head that rises above the water",
      "Eyes that shine just before it pulls you under",
    ],
  },
  regra: "Never answer a call from the water at night.",
  pergunta: "Would you open the door?",
  narracao_mp3: "ficha/voz-ficha.mp3",
  palavras: palavrasExemplo,
  imagens: {
    criatura: "ficha/img/criatura.png",
    fundo: "ficha/img/fundo-01.png",
    fundos: [
      "ficha/img/fundo-01.png",
      "ficha/img/fundo-02.png",
      "ficha/img/fundo-03.png",
      "ficha/img/fundo-04.png",
    ],
  },
  cenas: [
    { inicio_s: 0, fim_s: 6, tipo: "abertura", fundo: "ficha/img/fundo-01.png" },
    { inicio_s: 6, fim_s: 24, tipo: "ficha", fundo: "ficha/img/fundo-02.png" },
    { inicio_s: 24, fim_s: 40, tipo: "sinais", fundo: "ficha/img/fundo-03.png" },
    { inicio_s: 40, fim_s: 54, tipo: "regra", fundo: "ficha/img/fundo-04.png" },
    { inicio_s: 54, fim_s: 60, tipo: "pergunta", fundo: "ficha/img/fundo-03.png" },
  ],
};
