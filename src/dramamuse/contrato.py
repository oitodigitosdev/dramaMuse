"""Contrato do episodio publicavel: fonte unica dos limites usada pela geracao
do roteiro (llm, --reaproveitar) e pelo `--verificar` antes de publicar."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Checagem:
    nome: str
    ok: bool
    valor: str
    esperado: str

    @property
    def motivo(self) -> str:
        return f"{self.nome}: {self.valor} (esperado {self.esperado})"


def faixa(nome: str, valor: float, limites: tuple[float, float],
          unidade: str = "", casas: int = 1) -> Checagem:
    lo, hi = limites
    return Checagem(nome, lo <= valor <= hi, f"{valor:.{casas}f}{unidade}",
                    f"{lo:g} a {hi:g}{unidade}")


@dataclass(frozen=True)
class Contrato:
    cenas: tuple[int, int] = (5, 7)
    # edge-tts mediu 2,71-2,77 palavras/s (3 episodios de set/2026 com 91-92 palavras
    # = 33,1-33,5s; roteiro modelo de 110 = 40,6s): 106-113 caem em 38-42s nos extremos.
    palavras: tuple[int, int] = (106, 113)
    duracao_s: tuple[float, float] = (38.0, 42.0)
    # render normaliza em -14 LUFS; o loudnorm de passada unica entrega -14,3 a -15,0
    lufs: tuple[float, float] = (-16.0, -13.0)
    titulo_max: int = 100
    largura: int = 1080
    altura: int = 1920
    fps: int = 30
    codecs: str = "h264+aac"
    folga_fim_legenda_s: float = 0.5

    def checar_roteiro(self, roteiro: dict) -> list[Checagem]:
        cenas = roteiro.get("cenas", [])
        palavras = sum(len(str(c.get("fala", "")).split()) for c in cenas)
        titulo = str((roteiro.get("metadados") or {}).get("titulo_post", ""))
        return [
            faixa("cenas", len(cenas), self.cenas, casas=0),
            faixa("palavras", palavras, self.palavras, casas=0),
            faixa("titulo_post", len(titulo), (1, self.titulo_max), " caracteres", casas=0),
        ]

    def erros_roteiro(self, roteiro: dict) -> list[str]:
        return [c.motivo for c in self.checar_roteiro(roteiro) if not c.ok]


CONTRATO = Contrato()
