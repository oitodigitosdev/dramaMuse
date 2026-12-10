// Gera os assets do exemplo do piloto (PNGs simples + mp3 de silencio).
// Node puro, sem dependencias: PNG montado na mao com zlib.
// Uso: node scripts/gerar_exemplo_piloto.mjs

import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { deflateSync } from "node:zlib";

const raiz = join(dirname(fileURLToPath(import.meta.url)), "..");
const saida = join(raiz, "public", "piloto", "exemplo");
mkdirSync(saida, { recursive: true });

// ---------- PNG ----------
const tabelaCrc = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();

const crc32 = (buf) => {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i++) c = tabelaCrc[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
};

const chunk = (tipo, dados) => {
  const len = Buffer.alloc(4);
  len.writeUInt32BE(dados.length, 0);
  const t = Buffer.from(tipo, "ascii");
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(Buffer.concat([t, dados])), 0);
  return Buffer.concat([len, t, dados, crc]);
};

const encodePng = (canvas) => {
  const { w, h, data } = canvas;
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(w, 0);
  ihdr.writeUInt32BE(h, 4);
  ihdr[8] = 8; // bit depth
  ihdr[9] = 6; // RGBA
  const stride = w * 4;
  const raw = Buffer.alloc(h * (stride + 1));
  for (let y = 0; y < h; y++) {
    raw[y * (stride + 1)] = 0;
    data.copy(raw, y * (stride + 1) + 1, y * stride, (y + 1) * stride);
  }
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", ihdr),
    chunk("IDAT", deflateSync(raw, { level: 9 })),
    chunk("IEND", Buffer.alloc(0)),
  ]);
};

const canvas = (w, h) => ({ w, h, data: Buffer.alloc(w * h * 4, 0) });

const misturar = (c, x, y, r, g, b, a = 1) => {
  if (x < 0 || y < 0 || x >= c.w || y >= c.h || a <= 0) return;
  const i = (y * c.w + x) * 4;
  const d = c.data;
  if (a >= 1) {
    d[i] = r;
    d[i + 1] = g;
    d[i + 2] = b;
    d[i + 3] = 255;
    return;
  }
  const af = a;
  d[i] = Math.round(d[i] * (1 - af) + r * af);
  d[i + 1] = Math.round(d[i + 1] * (1 - af) + g * af);
  d[i + 2] = Math.round(d[i + 2] * (1 - af) + b * af);
  d[i + 3] = Math.max(d[i + 3], Math.round(255 * af));
};

const retangulo = (c, x0, y0, w, h, cor, a = 1) => {
  for (let y = Math.max(0, y0); y < Math.min(c.h, y0 + h); y++)
    for (let x = Math.max(0, x0); x < Math.min(c.w, x0 + w); x++) misturar(c, x, y, cor[0], cor[1], cor[2], a);
};

const circulo = (c, cx, cy, raio, cor, a = 1) => {
  const r2 = raio * raio;
  for (let y = Math.max(0, Math.floor(cy - raio)); y < Math.min(c.h, cy + raio); y++)
    for (let x = Math.max(0, Math.floor(cx - raio)); x < Math.min(c.w, cx + raio); x++) {
      const dx = x - cx;
      const dy = y - cy;
      if (dx * dx + dy * dy <= r2) misturar(c, x, y, cor[0], cor[1], cor[2], a);
    }
};

const brilho = (c, cx, cy, raio, cor) => {
  for (let r = raio; r > 0; r -= 2) circulo(c, cx, cy, r, cor, 0.035);
};

const gradienteVertical = (c, y0, y1, topo, base) => {
  for (let y = Math.max(0, y0); y < Math.min(c.h, y1); y++) {
    const t = (y - y0) / Math.max(1, y1 - y0 - 1);
    const r = Math.round(topo[0] + (base[0] - topo[0]) * t);
    const g = Math.round(topo[1] + (base[1] - topo[1]) * t);
    const b = Math.round(topo[2] + (base[2] - topo[2]) * t);
    for (let x = 0; x < c.w; x++) misturar(c, x, y, r, g, b, 1);
  }
};

const poligono = (c, pontos, cor, a = 1) => {
  const ys = pontos.map((p) => p[1]);
  const yMin = Math.max(0, Math.floor(Math.min(...ys)));
  const yMax = Math.min(c.h - 1, Math.ceil(Math.max(...ys)));
  for (let y = yMin; y <= yMax; y++) {
    const cruzamentos = [];
    for (let i = 0; i < pontos.length; i++) {
      const [x1, y1] = pontos[i];
      const [x2, y2] = pontos[(i + 1) % pontos.length];
      if ((y1 <= y && y2 > y) || (y2 <= y && y1 > y)) {
        cruzamentos.push(x1 + ((y - y1) / (y2 - y1)) * (x2 - x1));
      }
    }
    cruzamentos.sort((p, q) => p - q);
    for (let i = 0; i + 1 < cruzamentos.length; i += 2) {
      for (let x = Math.max(0, Math.floor(cruzamentos[i])); x < Math.min(c.w, Math.ceil(cruzamentos[i + 1])); x++)
        misturar(c, x, y, cor[0], cor[1], cor[2], a);
    }
  }
};

// pseudoaleatorio deterministico
const semente = (n) => () => {
  n = (n * 1664525 + 1013904223) >>> 0;
  return n / 4294967296;
};

const salvar = (nome, c) => {
  writeFileSync(join(saida, nome), encodePng(c));
  console.log("gerado", nome, `${c.w}x${c.h}`);
};

// ---------- fundos ----------
const bgPlanicie = () => {
  const c = canvas(1080, 1920);
  gradienteVertical(c, 0, 1350, [10, 14, 31], [43, 53, 85]);
  const rnd = semente(7);
  for (let i = 0; i < 140; i++) {
    const x = Math.floor(rnd() * 1080);
    const y = Math.floor(rnd() * 950);
    circulo(c, x, y, rnd() * 2 + 0.5, [230, 235, 255], 0.35 + rnd() * 0.5);
  }
  brilho(c, 820, 300, 160, [255, 236, 190]);
  circulo(c, 820, 300, 62, [248, 242, 218], 1);
  poligono(c, [[0, 1180], [250, 1030], [520, 1150], [800, 1030], [1080, 1120], [1080, 1380], [0, 1380]], [18, 24, 38]);
  poligono(c, [[0, 1280], [320, 1170], [700, 1270], [1080, 1190], [1080, 1500], [0, 1500]], [9, 13, 12]);
  gradienteVertical(c, 1350, 1920, [10, 16, 12], [4, 6, 5]);
  return c;
};

const bgFloresta = () => {
  const c = canvas(1080, 1920);
  gradienteVertical(c, 0, 1500, [7, 17, 12], [24, 44, 30]);
  const rnd = semente(21);
  for (let i = 0; i < 16; i++) {
    const x = Math.floor(rnd() * 1080);
    const w = 22 + Math.floor(rnd() * 46);
    const cor = [8 + Math.floor(rnd() * 8), 14 + Math.floor(rnd() * 10), 9];
    poligono(c, [[x, 1500], [x + w * 0.2, 120], [x + w, 120], [x + w * 1.4, 1500]], cor);
  }
  for (let i = 0; i < 22; i++) {
    const x = Math.floor(rnd() * 1080);
    const y = Math.floor(rnd() * 500) - 80;
    const r = 120 + Math.floor(rnd() * 160);
    circulo(c, x, y, r, [6, 14, 10], 0.9);
  }
  for (let i = 0; i < 5; i++) retangulo(c, 0, 720 + i * 120, 1080, 46, [190, 205, 210], 0.05);
  gradienteVertical(c, 1500, 1920, [9, 14, 10], [3, 5, 4]);
  return c;
};

const bgEstrada = () => {
  const c = canvas(1080, 1920);
  gradienteVertical(c, 0, 1060, [16, 18, 38], [180, 90, 42]);
  gradienteVertical(c, 700, 1060, [70, 40, 72], [255, 140, 70]);
  brilho(c, 300, 900, 240, [255, 150, 80]);
  circulo(c, 300, 900, 58, [255, 190, 120], 1);
  poligono(c, [[0, 1010], [250, 930], [600, 990], [900, 940], [1080, 990], [1080, 1100], [0, 1100]], [26, 20, 20]);
  gradienteVertical(c, 1060, 1920, [20, 18, 18], [6, 5, 5]);
  poligono(c, [[330, 1920], [750, 1920], [580, 1080], [500, 1080]], [34, 32, 34]);
  for (let i = 0; i < 9; i++) {
    const y = 1140 + i * 92;
    const largura = 10 + i * 3;
    retangulo(c, 540 - largura / 2, y, largura, 46, [220, 210, 180], 0.55);
  }
  return c;
};

// ---------- recortes transparentes ----------
const arvoreFrente = () => {
  const c = canvas(1080, 1920);
  const preto = [4, 5, 4];
  poligono(c, [[900, 1920], [940, 900], [1000, 300], [1080, 180], [1080, 1920]], preto);
  // mato alto na base, para a camada da frente aparecer em todo o quadro
  const rnd = semente(33);
  for (let i = 0; i < 90; i++) {
    const x = Math.floor(rnd() * 1080);
    const h = 120 + Math.floor(rnd() * 300);
    const largura = 8 + Math.floor(rnd() * 10);
    poligono(c, [[x, 1920], [x + largura, 1920], [x + largura + 30, 1920 - h], [x + 18, 1920 - h * 0.55]], preto);
  }
  poligono(c, [[960, 1000], [700, 780], [660, 800], [930, 1080]], preto);
  poligono(c, [[980, 720], [760, 520], [740, 560], [950, 800]], preto);
  poligono(c, [[1000, 520], [880, 300], [860, 340], [980, 590]], preto);
  poligono(c, [[1010, 1180], [1080, 1000], [1080, 1220]], preto);
  return c;
};

const silbonCorpo = () => {
  const c = canvas(600, 1000);
  const preto = [8, 8, 10];
  // corpo comprido com capa
  poligono(c, [[300, 210], [210, 300], [150, 720], [110, 1000], [490, 1000], [450, 720], [390, 300]], preto);
  // cabeca
  circulo(c, 300, 190, 52, preto);
  // chapeu de aba larga
  poligono(c, [[150, 160], [450, 160], [420, 120], [180, 120]], preto);
  poligono(c, [[230, 120], [240, 60], [360, 60], [370, 120]], preto);
  // bracos longos
  poligono(c, [[215, 300], [160, 330], [90, 760], [130, 780], [200, 390]], preto);
  poligono(c, [[385, 300], [440, 330], [510, 760], [470, 780], [400, 390]], preto);
  // olhos fracos (somem em silhueta)
  circulo(c, 278, 186, 7, [255, 190, 90], 0.9);
  circulo(c, 322, 186, 7, [255, 190, 90], 0.9);
  return c;
};

const silbonRosto = () => {
  const c = canvas(600, 600);
  const preto = [8, 8, 10];
  circulo(c, 300, 330, 180, preto);
  poligono(c, [[70, 190], [530, 190], [480, 120], [120, 120]], preto);
  poligono(c, [[200, 120], [215, 20], [385, 20], [400, 120]], preto);
  brilho(c, 238, 330, 70, [255, 170, 60]);
  brilho(c, 362, 330, 70, [255, 170, 60]);
  circulo(c, 238, 330, 26, [255, 196, 90], 1);
  circulo(c, 362, 330, 26, [255, 196, 90], 1);
  circulo(c, 238, 330, 11, [255, 245, 200], 1);
  circulo(c, 362, 330, 11, [255, 245, 200], 1);
  return c;
};

salvar("bg_planicie.png", bgPlanicie());
salvar("bg_floresta.png", bgFloresta());
salvar("bg_estrada.png", bgEstrada());
salvar("arvore_frente.png", arvoreFrente());
salvar("silbon_corpo.png", silbonCorpo());
salvar("silbon_rosto.png", silbonRosto());

const mascoteExemplo = (cor) => {
  const c = canvas(400, 1100);
  retangulo(c, 150, 340, 100, 500, cor);
  circulo(c, 200, 280, 84, [201, 141, 99]);
  retangulo(c, 130, 840, 54, 200, cor);
  retangulo(c, 216, 840, 54, 200, cor);
  return c;
};

for (const [nome, cor] of [
  ["parado_curioso", [79, 107, 58]],
  ["parado_medo", [79, 107, 58]],
  ["pavor", [79, 107, 58]],
  ["andando", [79, 107, 58]],
  ["correndo", [79, 107, 58]],
  ["lanterna", [79, 107, 58]],
  ["encolhido", [79, 107, 58]],
  ["alivio", [79, 107, 58]],
  ["grito", [79, 107, 58]],
]) {
  salvar(`mascote_${nome}.png`, mascoteExemplo(cor));
}

// ---------- audio ----------
const mp3 = join(saida, "silencio.mp3");
try {
  execFileSync(
    "ffmpeg",
    ["-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "15", "-q:a", "9", mp3],
    { stdio: "ignore" },
  );
  console.log("gerado silencio.mp3");
} catch (erro) {
  console.error("ffmpeg falhou ao gerar o mp3:", erro.message);
  process.exit(1);
}
