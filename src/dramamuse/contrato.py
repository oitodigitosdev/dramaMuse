"""Contrato do episodio publicavel por perfil: fonte unica dos limites usada pela
geracao do roteiro (llm, --reaproveitar), pelo `--verificar` e pelo publicar.

`CONTRATO` e o perfil PT (a geracao so existe em PT por enquanto); `verificar`
e `publicar` usam `perfil_ativo()`, escolhido por DRAMAMUSE_PERFIL."""
from __future__ import annotations

import os
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .verificar import EstadoChecagem


@dataclass(frozen=True)
class Checagem:
    nome: str
    ok: bool
    valor: str
    esperado: str
    estado: EstadoChecagem | None = None
    obrigatoria: bool = True

    def __post_init__(self) -> None:
        estado = self.estado or ("PASS" if self.ok else "FAIL")
        if estado not in ("PASS", "FAIL", "NOT_MEASURED"):
            raise ValueError(f"estado de checagem invalido: {estado!r}")
        object.__setattr__(self, "estado", estado)
        object.__setattr__(self, "ok", estado == "PASS" or
                           (estado == "NOT_MEASURED" and not self.obrigatoria))

    @property
    def motivo(self) -> str:
        if self.estado == "NOT_MEASURED":
            return f"{self.nome}: nao medido; {self.valor} (esperado {self.esperado})"
        return f"{self.nome}: {self.valor} (esperado {self.esperado})"


def faixa(nome: str, valor: float, limites: tuple[float, float],
          unidade: str = "", casas: int = 1) -> Checagem:
    lo, hi = limites
    return Checagem(nome, lo <= valor <= hi, f"{valor:.{casas}f}{unidade}",
                    f"{lo:g} a {hi:g}{unidade}")


@dataclass(frozen=True)
class Contrato:
    nome: str = "pt_40s"
    cenas: tuple[int, int] = (5, 7)
    # so sanidade: quem decide e a duracao medida. O edge-tts fez 2,4-3,2 palavras/s em
    # 19 roteiros reais (set/2026); com o ajuste de ritmo, 90-140 palavras cabem em 40s.
    palavras: tuple[int, int] = (90, 140)
    palavras_alvo: int = 120
    duracao_s: tuple[float, float] = (38.0, 42.0)
    duracao_alvo_s: float = 40.0
    # pontos de rate do edge-tts em torno do ritmo base (+10%): de 0% a +20%
    ajuste_ritmo_max_pct: int = 10
    # render normaliza em -14 LUFS; o loudnorm de passada unica entrega -14,3 a -15,0
    lufs: tuple[float, float] = (-16.0, -13.0)
    titulo_max: int = 100
    largura: int = 1080
    altura: int = 1920
    fps: int = 30
    codecs: str = "h264+aac"
    folga_fim_legenda_s: float = 0.5
    servicos: tuple[str, ...] = ("youtube", "instagram", "tiktok")
    # sem tomadas: uma imagem por cena (cena-NN.png). Com tomadas: imagem-NN.png e,
    # no manifesto, as tomadas; uma imagem pode voltar em outra tomada com outro movimento
    tomadas: tuple[int, int] | None = None
    imagens: tuple[int, int] | None = None
    tomada_s: tuple[float, float] = (1.8, 6.0)
    tomada_media_max_s: float = 4.5
    movimentos_distintos_min: int = 4
    # Taxa real da voz (palavras/s: mais lenta, mais rapida), medida em episodios
    # narrados. Com ela a duracao e estimada ANTES do TTS. None = sem estimativa
    # (PT: o edge ajusta o ritmo depois de medir).
    palavras_por_s: tuple[float, float] | None = None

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

    def duracao_estimada(self, palavras: int) -> tuple[float, float] | None:
        """(mais curta, mais longa) em segundos pela taxa medida da voz."""
        if not self.palavras_por_s:
            return None
        lenta, rapida = self.palavras_por_s
        return palavras / rapida, palavras / lenta

    def palavras_que_cabem(self) -> tuple[int, int] | None:
        """Faixa de palavras cuja duracao estimada cabe inteira em `duracao_s`."""
        if not self.palavras_por_s:
            return None
        import math
        lenta, rapida = self.palavras_por_s
        lo, hi = self.duracao_s
        return math.ceil(lo * rapida), math.floor(hi * lenta)

    def checar_duracao_estimada(self, palavras: int) -> Checagem | None:
        """Antes do TTS: a narracao de `palavras` cabe em `duracao_s` nas duas taxas?"""
        est = self.duracao_estimada(palavras)
        if est is None:
            return None
        curta, longa = est
        lo, hi = self.duracao_s
        lenta, rapida = self.palavras_por_s
        p_lo, p_hi = self.palavras_que_cabem()
        return Checagem(
            "duracao_estimada", lo <= curta and longa <= hi,
            f"{palavras} palavras ~ {curta:.0f}-{longa:.0f}s a {lenta:g}-{rapida:g} palavras/s",
            f"{lo:g}-{hi:g}s, ou seja {p_lo}-{p_hi} palavras")


PT_40S = Contrato()
# TikTok Creator Rewards exige "over 1 minute": piso de 61s. Gemini nao tem rate.
# Voz Gemini medida (ffprobe da narracao.mp3): S01E12 163 palavras em 94,4s = 1,73/s;
# S01E13 (2026-10-05) 169 palavras em 101,5s = 1,665/s.
#
# v2.4 (05/11/2026, decisao do Jarvis): os roteiros aprovados E21-E30 (237-259
# palavras, media 8,5+ dos juizes cegos) e que mandam no formato; o episodio sai com
# ~1:45-1:50. A faixa antiga de 61-95s / 106-157 palavras barrava todo roteiro
# aprovado antes do TTS (`checar_aprovado_cabe`).
#
# A taxa da voz foi MEDIDA de novo em 05/11/2026, com o E21 aprovado (251 palavras):
# sintese Gemini direta = 93,2 s (2,69 palavras/s) e pipeline completo = 106,0 s
# (2,37 palavras/s, com as pausas entre cenas). Os 1,66-1,73 palavras/s de E12/E13
# (set/2026) nao valem mais para a voz de hoje: com eles o E21 "duraria" 145 s.
# Por isso a faixa e (90, 120) s, alvo 105 s, com 2,30-2,42 palavras/s.
#
# Tomadas: a media de 4,5 s continua; em ~106 s isso da ~24 tomadas, entao a faixa
# vira (20, 44) — o teto de 22 tinha sido escrito para 75 s.
EN_FOLCLORE = replace(PT_40S, nome="en_folclore", cenas=(6, 8), palavras=(230, 260),
                      palavras_alvo=245, duracao_s=(90.0, 120.0), duracao_alvo_s=105.0,
                      ajuste_ritmo_max_pct=0, tomadas=(20, 44), imagens=(12, 16),
                      palavras_por_s=(2.30, 2.42))
PERFIS = {c.nome: c for c in (PT_40S, EN_FOLCLORE)}


def contrato_do_roteiro(contrato: Contrato, roteiro: dict) -> Contrato:
    """A rubrica dos avulsos admite 220 a 270 palavras."""
    if contrato.nome == "en_folclore" and roteiro.get("avulso") is True:
        return replace(contrato, palavras=(220, 270))
    return contrato
CONTRATO = PT_40S


def perfil(nome: str) -> Contrato:
    if nome not in PERFIS:
        raise ValueError(f"perfil desconhecido: {nome!r} (validos: {', '.join(PERFIS)})")
    return PERFIS[nome]


def perfil_ativo() -> Contrato:
    return perfil(os.environ.get("DRAMAMUSE_PERFIL") or PT_40S.nome)
