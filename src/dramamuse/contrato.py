"""Contrato do episodio publicavel por perfil: fonte unica dos limites usada pela
geracao do roteiro (llm, --reaproveitar), pelo `--verificar` e pelo publicar.

`CONTRATO` preserva o perfil PT para uso interno. A geração diária usa o perfil
EN; `verificar` identifica o perfil do artefato e `publicar` exige seu recibo."""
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
class RegrasRoteiro:
    """Limites editoriais e a rubrica. Unica copia editavel de palavras e duracao.

    `referencia_duracao_s` e `referencia_palavras_por_s` sao rotulo de pesquisa.
    Nao estimam a voz e nao aprovam episodio. `evidencia_palavras_por_s` guarda
    uma medicao antiga e tambem nao e portao. `duracao_flexivel` torna
    `duracao_s` uma meta editorial, sem bloquear uma historia aprovada.
    """
    versao: str
    palavras: tuple[int, int]
    palavras_alvo: int
    duracao_s: tuple[float, float]
    duracao_alvo_s: float
    rubrica: str = ""
    referencia_duracao_s: float | None = None
    referencia_palavras_por_s: tuple[float, float] | None = None
    evidencia_palavras_por_s: tuple[float, float] | None = None
    entrega_voz: str = ""
    duracao_flexivel: bool = False
    # Roteiro modelado: texto veio pronto de um viral, sem meta de palavras nem
    # de duracao; a historia e o ritmo nao sao reescritos para caber numa faixa.
    sem_meta: bool = False


REGRAS_PT = RegrasRoteiro(
    versao="pt-40s-interno",
    palavras=(90, 140),
    palavras_alvo=120,
    duracao_s=(38.0, 42.0),
    duracao_alvo_s=40.0,
)

RUBRICA_EN = (
    "Judge a standalone spoken story, comprehensible without earlier videos: "
    "a compelling self-contained hook, a named "
    "protagonist and stakes, a sensory manifestation, escalating tension with "
    "a failed attempt, repeated tension and worsening danger, an earned twist shown through action, "
    "a resolution, and a closing new present threat or ambiguity. Avoid "
    "mechanical repetition of the opening. Natural narration, no encyclopedia "
    "definition or AI cliches. Evaluate causal narrative, editorial retention potential, "
    "spoken prose, emotional involvement and viral potential without claiming measured "
    "audience results. Respect the standalone story and its own supernatural rules, "
    "objects and geography. Do not reject for word count or duration."
)

REGRAS_EN = RegrasRoteiro(
    versao="en-avulso-2026-11-17",
    palavras=(270, 290),
    palavras_alvo=280,
    duracao_s=(61.0, 65.0),
    duracao_alvo_s=63.0,
    rubrica=RUBRICA_EN,
    referencia_duracao_s=60.0,
    referencia_palavras_por_s=(4.5, 4.8),
    entrega_voz=(
        "Brisk, fluent, natural adult narration. "
        "Do not shout, rush individual words, or drag."
    ),
    duracao_flexivel=True,
)

# Ritmo de short (30 fps): o render divide cada cena em tomadas de ate 4,0 s
# (alvo ~3,5 s) e aplica ate dois cortes de gancho (2,0 s e 3,5 s, ou 3,8 s no
# EN pelo piso de 1,8 s) na imagem de abertura. `render.py` importa daqui para
# manter `limites_tomadas` e o planejador ligados sem numero magico.
# O `--verificar` continua aceitando ate 6 s (`tomada_s[1]`) em episodio antigo.
TOMADA_MAX_FRAMES = 120
TOMADA_ALVO_FRAMES = 105
GANCHO_PRIMEIRO_CORTE_FRAMES = 60
GANCHO_FIM_FRAMES = 105
GANCHO_CORTES_BASE_FRAMES = (GANCHO_PRIMEIRO_CORTE_FRAMES, GANCHO_FIM_FRAMES)


@dataclass(frozen=True)
class Contrato:
    nome: str = "pt_40s"
    regras: RegrasRoteiro = REGRAS_PT
    cenas: tuple[int, int] = (5, 7)
    # pontos de rate do edge-tts em torno do ritmo base (+10%): de 0% a +20%.
    # O EN diario fica em 0: nao ha segunda sintese nem compressao do audio.
    ajuste_ritmo_max_pct: int = 10
    # render normaliza em -14 LUFS; o loudnorm de passada unica entrega -14,3 a -15,0
    lufs: tuple[float, float] = (-16.0, -13.0)
    titulo_max: int = 100
    largura: int = 1080
    altura: int = 1920
    fps: int = 30
    codecs: str = "h264+aac"
    folga_fim_legenda_s: float = 0.5
    # Com recibo Whisper valido (`alinhamento.json`), a ultima legenda termina na
    # ultima palavra e a voz deixa cauda silenciosa natural antes do fim do video;
    # exceder o video ou operar sem recibo valido continua limitado a `folga_fim_legenda_s`.
    folga_fim_legenda_whisper_s: float = 1.0
    servicos: tuple[str, ...] = ("youtube", "instagram", "tiktok")
    # sem tomadas: uma imagem por cena (cena-NN.png). Com tomadas: imagem-NN.png e,
    # no manifesto, as tomadas; uma imagem pode voltar em outra tomada com outro movimento
    tomadas: tuple[int, int] | None = None
    imagens: tuple[int, int] | None = None
    tomada_s: tuple[float, float] = (1.8, 6.0)
    tomada_media_max_s: float = 4.5
    movimentos_distintos_min: int = 4
    # Modo modelado: o teto de tomadas acompanha o menor plano permitido
    # (ceil(segundos / tomada_s[0])), porque cada ancora abre um plano.
    tomadas_teto_por_segundo: float | None = None
    # Taxa medida da voz, so quando existe medicao nova. None nao estima.
    # A referencia de pesquisa mora em `regras` e nao entra aqui.
    palavras_por_s: tuple[float, float] | None = None

    @property
    def palavras(self) -> tuple[int, int]:
        return self.regras.palavras

    @property
    def palavras_alvo(self) -> int:
        return self.regras.palavras_alvo

    @property
    def duracao_s(self) -> tuple[float, float]:
        return self.regras.duracao_s

    @property
    def duracao_alvo_s(self) -> float:
        return self.regras.duracao_alvo_s

    def checar_roteiro(self, roteiro: dict) -> list[Checagem]:
        cenas = roteiro.get("cenas", [])
        palavras = sum(len(str(c.get("fala", "")).split()) for c in cenas)
        titulo = str((roteiro.get("metadados") or {}).get("titulo_post", ""))
        return [
            faixa("cenas", len(cenas), self.cenas, casas=0),
            *([] if self.regras.sem_meta or self.nome == "en_folclore"
              else [faixa("palavras", palavras, self.palavras, casas=0)]),
            faixa("titulo_post", len(titulo), (1, self.titulo_max), " caracteres", casas=0),
        ]

    def erros_roteiro(self, roteiro: dict) -> list[str]:
        return [c.motivo for c in self.checar_roteiro(roteiro) if not c.ok]

    def limites_tomadas(self, segundos: float) -> tuple[int, int]:
        """A voz flexivel amplia o plano, com folga para cortes por cena e gancho."""
        import math
        if self.tomadas is None:
            raise ValueError("perfil sem tomadas")
        if not math.isfinite(segundos) or segundos <= 0:
            raise ValueError("duracao das tomadas deve ser finita e positiva")
        if self.tomadas_teto_por_segundo is not None:
            minimo = self.tomadas[0]
            return minimo, max(minimo, math.ceil(segundos / self.tomadas_teto_por_segundo))
        if not self.regras.duracao_flexivel:
            return self.tomadas
        minimo, teto = self.tomadas
        cenas_max = self.cenas[1]
        por_cena = (self.imagens[1] // cenas_max) if self.imagens else 1
        cortes_gancho = len(GANCHO_CORTES_BASE_FRAMES)
        # Pior caso por construcao:
        # - ritmo alvo (`TOMADA_ALVO_FRAMES`) + ate 1 tomada extra por cena quando
        #   a ancora parte a cena em dois intervalos que cruzam `TOMADA_MAX_FRAMES`;
        # - teto por tomada (`TOMADA_MAX_FRAMES`) com `por_cena` intervalos/cena;
        # - mais os cortes do gancho na imagem de abertura.
        pelo_alvo = max(minimo, math.ceil(segundos * self.fps / TOMADA_ALVO_FRAMES)) + cenas_max
        pelo_teto = math.ceil(segundos * self.fps / TOMADA_MAX_FRAMES) + por_cena * cenas_max
        necessario = max(pelo_alvo, pelo_teto) + cortes_gancho
        return minimo, max(teto, necessario)

    def checar_duracao(self, segundos: float) -> Checagem:
        """Mede sempre; a meta flexivel nao reprova uma historia aprovada."""
        import math
        lo, hi = self.duracao_s
        valida = math.isfinite(segundos) and segundos > 0
        if self.regras.sem_meta:
            return Checagem("duracao", valida and segundos <= hi, f"{segundos:.1f}s",
                            f"sem meta de duracao; no maximo {hi:g}s")
        dentro = lo <= segundos <= hi
        flexivel = self.regras.duracao_flexivel
        esperado = (f"meta orientativa {lo:g}-{hi:g}s; preservar coerencia e voz natural"
                    if flexivel else f"{lo:g} a {hi:g}s")
        valor = f"{segundos:.1f}s"
        if flexivel and not dentro:
            valor += "; fora da meta orientativa, sem bloqueio por tempo"
        return Checagem("duracao", valida and (flexivel or dentro), valor, esperado)

    def duracao_estimada(self, palavras: int) -> tuple[float, float] | None:
        """(mais curta, mais longa) em segundos pela taxa medida da voz."""
        if self.regras.duracao_flexivel or not self.palavras_por_s:
            return None
        lenta, rapida = self.palavras_por_s
        return palavras / rapida, palavras / lenta

    def palavras_que_cabem(self) -> tuple[int, int] | None:
        """Faixa de palavras cuja duracao estimada cabe inteira em `duracao_s`."""
        if self.regras.duracao_flexivel or not self.palavras_por_s:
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
# TikTok Creator Rewards: video original de alta qualidade com mais de um minuto.
# Meta orientativa 61-65 s, alvo pratico 63 s, sem bloqueio por tempo. Cerca de 60 s e 4,5-4,8 palavras/s
# ficam na rubrica como referencia de pesquisa, nao como taxa da voz.
# O teto de tomadas acompanha a voz medida; imagens seguem 12-16.
# Sem palavras_por_s: nao ha estimador ate medir a voz pedida.
EN_FOLCLORE = replace(PT_40S, nome="en_folclore", regras=REGRAS_EN, cenas=(6, 8),
                      ajuste_ritmo_max_pct=0, tomadas=(12, 30), imagens=(12, 16))

# Roteiro modelado: a transcricao/storyboard vem pronto de um viral, entao o
# contrato nao pede palavras, duracao nem 2 imagens por cena. Cada ancora vira
# um plano de 1,0 s a 6,0 s; o teto de tomadas e ceil(duracao / 1,0 s).
# YouTube Shorts recusa video acima de 3 min; o modelado nao tem meta, so este teto.
LIMITE_SHORTS_S = 179.0
REGRAS_EN_MODELADO = replace(
    REGRAS_EN, versao="en-modelado-2026-11-19", palavras=(0, 0), palavras_alvo=0,
    duracao_s=(0.0, LIMITE_SHORTS_S), duracao_alvo_s=0.0, entrega_voz="", sem_meta=True)
EN_MODELADO = replace(
    EN_FOLCLORE, nome="en_modelado", regras=REGRAS_EN_MODELADO, cenas=(1, 40),
    tomadas=(1, 1), tomadas_teto_por_segundo=1.0, imagens=None,
    tomada_s=(1.0, 6.0), tomada_media_max_s=6.0)

PERFIS = {c.nome: c for c in (PT_40S, EN_FOLCLORE, EN_MODELADO)}
# O modelado e um contrato de roteiro, nao um canal: publica pelo perfil do canal EN.
CANAL_DO_CONTRATO = {EN_MODELADO.nome: EN_FOLCLORE.nome}


def canal_do_contrato(nome: str) -> str:
    """Perfil de publicacao (canal, servicos Buffer) de um contrato verificado."""
    return CANAL_DO_CONTRATO.get(nome, nome)


def eh_modelado(roteiro: object) -> bool:
    """O roteiro modelado se declara no topo; ausencia do campo e EN normal."""
    return isinstance(roteiro, dict) and roteiro.get("modo") == "modelado"


def para_roteiro(roteiro: dict | None) -> Contrato:
    """Contrato que vale para este roteiro: modelado quando `modo=modelado`,
    senao o perfil ativo."""
    return EN_MODELADO if eh_modelado(roteiro) else perfil_ativo()


def contrato_do_roteiro(contrato: Contrato, roteiro: dict) -> Contrato:
    """O avulso usa as mesmas regras do perfil. O modo so muda o design da imagem."""
    return contrato
CONTRATO = PT_40S


def perfil(nome: str) -> Contrato:
    if nome not in PERFIS:
        raise ValueError(f"perfil desconhecido: {nome!r} (validos: {', '.join(PERFIS)})")
    return PERFIS[nome]


def perfil_ativo() -> Contrato:
    return perfil(os.environ.get("DRAMAMUSE_PERFIL") or PT_40S.nome)
