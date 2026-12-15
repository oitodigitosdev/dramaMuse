// Contrato de props do piloto "recortes animados".
// Compartilhado com o JSON gerado pelo lado Python.
// Todos os tempos sao em segundos absolutos (0 = inicio do video).

export type Estilo = "recortes" | "silhueta";

export type Plano = "fundo_longe" | "meio" | "frente";

export type Entrada =
  | "nenhuma"
  | "desliza_esq"
  | "desliza_dir"
  | "sobe"
  | "surge"
  | "entra_esq"
  | "entra_dir"
  | "cai"
  | "pop";

export type Enquadramento = "geral" | "medio" | "close" | "detalhe";

export type Transicao = "corte" | "whip_esq" | "whip_dir" | "flash" | "preto";

export type PlanoCfg = {
  ini: number;
  fim: number;
  /** Zoom de referência do enquadramento (compatibilidade). */
  zoom: number;
  /** Zoom/foco prontos calculados no Python: o kit só interpola. */
  zoom_ini: number;
  zoom_fim: number;
  foco_x: number;
  foco_y: number;
  foco_x_ini: number;
  foco_x_fim: number;
  foco_y_ini: number;
  foco_y_fim: number;
  mov: Mov;
  enquadramento: Enquadramento;
  alvo: string | null;
};

export type EfeitoCfg = {
  tipo: "flash" | "tremor" | "rastro_chicote" | "pulsa_olhos";
  t: number;
  alvo: string | null;
};

export type Anim = "nenhuma" | "respira" | "balanca" | "treme" | "flutua";

export type Expressao = "neutro" | "medo" | "pavor" | "grito" | "alivio" | "curioso";

export type Pose = "parado" | "andando" | "correndo" | "encolhido" | "lanterna";

export type Olhando = "esq" | "dir" | "frente";

export type Mov = "push_in" | "pull_out" | "pan_esq" | "pan_dir" | "parada" | "punch_in" | "tremor";

export type TipoParticula = "nenhuma" | "vagalumes" | "poeira" | "chuva" | "neblina" | "folhas";

export type TipoInsercao = "ficha" | "bilhete";

export type Palavra = {
  t: string;
  ini: number;
  fim: number;
};

export type Camada = {
  papel?: string;
  id?: string;
  src: string;
  plano: Plano;
  x: number;
  y: number;
  altura: number;
  /** Largura/altura real do PNG, para a caixa bater com a imagem. */
  aspecto?: number;
  entrada: Entrada;
  espelhar?: boolean;
  anim: Anim;
  /** Troca de pose dentro da cena (o PNG ativo muda a partir de `em`). */
  trocas?: CamadaTroca[];
  /** Segundos depois do início da cena (positivo) ou antes do fim (negativo). */
  atraso_s?: number;
  /** Entra/sai no instante absoluto (s) da palavra marcada. */
  aparece_em?: number;
  sai_em?: number | null;
  /** Profundidade: maior = na frente. O mascote fica em 0. */
  z?: number;
  /** Sombra de contato sob a base. */
  chao?: boolean;
  /** Impressa no chão: perspectiva deitada, ancorada pela base. */
  deitado?: boolean;
  /** Desenhada toda preta a 85% com blur de 3 px. */
  silhueta?: boolean;
  /** Desenhada por cima da vinheta final. */
  sobre_escuro?: boolean;
  /** Ponto da mão relativo à caixa (0..1), para o rastro do chicote. */
  mao?: { x: number; y: number };
  /** Na variante silhueta, mantém um brilho amarelo nos olhos. */
  olhos_brilham?: boolean;
  /** Posição dos olhos relativa à caixa da camada (0..1). */
  olhos?: { x: number; y: number };
};

export type MascoteCfg = {
  id?: string;
  /** PNG da pose em `public/piloto/img`. */
  src: string;
  x: number;
  y: number;
  altura: number;
  aspecto?: number;
  expressao: Expressao;
  pose: Pose;
  olhando: Olhando;
  /** Pose de lado espelhada (olhando para a esquerda). */
  espelhar?: boolean;
  entrada?: Entrada;
  atraso_s?: number;
  aparece_em?: number;
  sai_em?: number | null;
  z?: number;
  chao?: boolean;
};

export type CameraCfg = {
  mov: Mov;
  intensidade: number;
};

export type BrilhoCfg = {
  x: number;
  y: number;
  cor: string;
  raio: number;
  pisca: boolean;
};

export type InsercaoCfg = {
  tipo: TipoInsercao;
  titulo: string;
  subtitulo?: string;
  linhas?: string[];
  imagem?: string;
  ini: number; // relativo a cena
  fim: number; // relativo a cena
  /** Centro do cartão em fração do quadro (calculado no Python). */
  x?: number;
  y?: number;
  /** Largura/altura do cartão em fração do quadro. */
  largura?: number;
  altura?: number;
  /** Instantes (s, relativos à cena) em que cada linha entra. */
  linhas_tempos?: number[];
};

export type CenaCfg = {
  id: string;
  ini: number;
  fim: number;
  fundo: string;
  camadas: Camada[];
  mascote: MascoteCfg | null;
  camera: CameraCfg;
  planos?: PlanoCfg[];
  transicao?: Transicao;
  efeitos?: EfeitoCfg[];
  grama_frente?: boolean;
  cor_grama?: string;
  /** Asfalto molhado: reflexo da figura no chão em vez de grama. */
  reflexo_chao?: boolean;
  /** Gancho do 1º plano: quadro escuro e snap zoom no close do mascote. */
  gancho?: GanchoCfg;
  /** Cena `tensao` com o mascote de lanterna: feixe pisca e ele treme. */
  lanterna_tensao?: boolean;
  /** A chuva passa na frente da caveira do fim. */
  chuva_no_fim?: boolean;
  vinheta_fecha?: boolean;
  loop_s?: number;
  particulas: TipoParticula;
  brilho: BrilhoCfg | null;
  insercao: InsercaoCfg | null;
  /** Centro vertical da legenda (0.86 baixa; 0.14 quando foge de um rosto). */
  legenda?: { y: number };
  palavras_chave: string[];
};

export type CamadaTroca = {
  src: string;
  /** Instante absoluto (s) da troca de pose. */
  em: number;
};

export type GanchoCfg = {
  /** Segundos de quadro escuro antes do corte (0,4). */
  escuro_s: number;
  /** Snap zoom do close: de `zoom_ini` até `zoom_fim` em `frames`. */
  zoom_ini: number;
  zoom_fim: number;
  frames: number;
  tremor: boolean;
};

export type RoletaCriatura = {
  id: string;
  nome: string;
  epiteto: string;
};

export type RoletaCfg = {
  pergunta: string;
  cor: string;
  criaturas: RoletaCriatura[];
  escolhida: RoletaCriatura;
  indice: number;
  /** Asset (recorte) da criatura sorteada, para o retrato da revelação. */
  asset: string;
  imagem: string;
  /** Segundos absolutos da abertura. */
  ini: number;
  revelar_em: number;
  fim: number;
};

export type PilotoProps = {
  estilo: Estilo;
  fps: number;
  largura: number;
  altura: number;
  duracao_s: number;
  audio: string;
  palavras: Palavra[];
  cenas: CenaCfg[];
  /** T5 Roleta: abertura animada que sorteia e revela a criatura da noite. */
  roleta?: RoletaCfg;
  elenco?: {
    formato: "top5" | "duelo";
    figuras: {nome: string; src: string; cena: number}[];
  };
  /** Loop final: a cena e o quadro que fecham o vídeo (igual ao 1º quadro). */
  loop?: { cena: string; frame: number };
};

export const FATOR_PLANO: Record<Plano, number> = {
  fundo_longe: 0.3,
  meio: 0.6,
  frente: 1.0,
};

const textoExemplo =
  "On the road behind the field a boy heard a whistle in the dark He ran fast through the tall grass but the whistle followed him closer and closer until the forest went silent and cold";

const palavrasExemplo: Palavra[] = textoExemplo.split(" ").map((t, i) => ({
  t,
  ini: 0.15 + i * 0.4,
  fim: 0.15 + i * 0.4 + 0.34,
}));

// Props de exemplo para abrir no Studio sem --props.
// Dependem de rodar scripts/gerar_exemplo_piloto.mjs antes.
export const defaultProps: PilotoProps = {
  estilo: "recortes",
  fps: 30,
  largura: 1080,
  altura: 1920,
  duracao_s: 15,
  audio: "piloto/exemplo/silencio.mp3",
  palavras: palavrasExemplo,
  cenas: [
    {
      id: "s01",
      ini: 0,
      fim: 5.2,
      fundo: "piloto/exemplo/bg_planicie.png",
      camadas: [
        {
          src: "piloto/exemplo/arvore_frente.png",
          plano: "frente",
          x: 0.82,
          y: 1.0,
          altura: 0.55,
          entrada: "sobe",
          espelhar: false,
          anim: "balanca",
        },
      ],
      mascote: { src: "piloto/exemplo/mascote_lanterna.png", aspecto: 0.497, x: 0.34, y: 0.92, altura: 0.3, expressao: "medo", pose: "lanterna", olhando: "dir", espelhar: false },
      camera: { mov: "push_in", intensidade: 0.6 },
      particulas: "vagalumes",
      brilho: { x: 0.72, y: 0.3, cor: "#ffb347", raio: 0.18, pisca: true },
      insercao: null,
      palavras_chave: ["whistle", "behind"],
    },
    {
      id: "s02",
      ini: 5.2,
      fim: 10.1,
      fundo: "piloto/exemplo/bg_floresta.png",
      camadas: [
        {
          src: "piloto/exemplo/silbon_corpo.png",
          plano: "meio",
          x: 0.66,
          y: 0.95,
          altura: 0.8,
          entrada: "surge",
          espelhar: false,
          anim: "respira",
        },
      ],
      mascote: { src: "piloto/exemplo/mascote_encolhido.png", aspecto: 0.495, x: 0.3, y: 0.94, altura: 0.26, expressao: "pavor", pose: "encolhido", olhando: "esq", espelhar: true },
      camera: { mov: "pan_dir", intensidade: 0.7 },
      particulas: "neblina",
      brilho: null,
      insercao: {
        tipo: "ficha",
        titulo: "EL SILBON",
        subtitulo: "THE WHISTLER",
        linhas: ["Folclore dos Llanos", "Assobia antes de aparecer"],
        imagem: "piloto/exemplo/silbon_rosto.png",
        ini: 0.6,
        fim: 4.2,
      },
      palavras_chave: ["whistle", "dark"],
    },
    {
      id: "s03",
      ini: 10.1,
      fim: 15,
      fundo: "piloto/exemplo/bg_estrada.png",
      camadas: [
        {
          src: "piloto/exemplo/silbon_corpo.png",
          plano: "frente",
          x: 0.54,
          y: 0.9,
          altura: 0.6,
          entrada: "desliza_dir",
          espelhar: true,
          anim: "flutua",
        },
      ],
      mascote: { src: "piloto/exemplo/mascote_correndo.png", aspecto: 0.631, x: 0.28, y: 0.95, altura: 0.28, expressao: "grito", pose: "correndo", olhando: "frente", espelhar: false },
      camera: { mov: "punch_in", intensidade: 0.8 },
      particulas: "chuva",
      brilho: { x: 0.5, y: 0.62, cor: "#ff3b30", raio: 0.1, pisca: true },
      insercao: null,
      palavras_chave: ["forest", "silent"],
    },
  ],
};
