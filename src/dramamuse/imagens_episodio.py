"""Registro e preparacao das imagens do episodio (T1).

Concentra o trecho de imagens do `pipeline._gerar_episodio`: o produtor que
gera ou reusa cada imagem, a proveniencia (`recuperacao.registrar_imagem`) e a
montagem da lista `imagens`/`origens` que vai ao manifesto. O coordenador
(`pipeline`) so escolhe a trilha, roda `recuperacao.executar` e entrega o
resultado ao render.

A retomada reusa a imagem paga pelo recibo de proveniencia (hash do arquivo),
nunca pelo nome sozinho: a origem so entra no manifesto quando o recibo valida
o byte ou quando o proprio manifesto do episodio ja registrava a imagem. Sem
nenhuma das duas fontes, a imagem e regerada e a origem vem do provedor.
"""
from __future__ import annotations

import glob
import hashlib
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context

from . import capa as capa_mod
from . import minimax
from . import modelado as modelado_mod
from . import recuperacao as rec

# Origem que o produtor grava quando nao ha recibo valido nem registro anterior.
# E o que impede o verificador de adivinhar MiniMax apenas pelo tamanho do PNG.
ORIGEM_DESCONHECIDA = "desconhecida"


def _opcoes_imagem_avulsa(img: dict, indice: int) -> dict:
    from . import estilo_xilogravura as estilo
    return {"model": estilo.MODELO, "width": estilo.LARGURA, "height": estilo.ALTURA,
            "seed": estilo.seed_para(indice)}


def _prompt_da_imagem(descricao: str, personagens: str = "",
                      perfil: str | None = None, *, avulso: bool | None = None) -> str:
    """Prompt de imagem do episodio: xilogravura sombria (`estilo_xilogravura`).

    `personagens`, `perfil` e `avulso` ficam na assinatura dos chamadores
    historicos; o estilo nao muda com o perfil.
    """
    from .estilo_xilogravura import prompt_final
    return prompt_final(descricao)


def imagem_valida(dest: str) -> bool:
    """O PNG abre e decodifica (nao basta existir o arquivo)."""
    try:
        from PIL import Image
        with Image.open(dest) as imagem:
            imagem.load()
        return True
    except (OSError, ValueError):
        return False


def _sha256_arquivo(path: str) -> str | None:
    try:
        with open(path, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    except OSError:
        return None


class ProdutorImagens:
    """Gera/reusa as imagens do episodio e mantem a proveniencia no sidecar.

    Uma instancia atende a etapa `imagens` inteira, inclusive uma segunda
    chamada do fallback ffmpeg: `imagens_desta_execucao` guarda os recibos
    gravados neste job para que a retentativa no mesmo processo nao volte a
    exigir hash de uma execucao anterior.
    """

    def __init__(self, pasta: str, roteiro: dict, ct, *, dry_run: bool,
                 reaproveitar: bool, roteiro_avulso: dict | None, avulso: bool,
                 custo_runware: dict | None, imagens_compativeis: bool,
                 origens_antigas: list | None = None, remotion_ativo: bool = False,
                 total_imagens_tomadas: int = 0):
        self.pasta = pasta
        self.roteiro = roteiro
        self.ct = ct
        self.dry_run = dry_run
        self.reaproveitar = reaproveitar
        self.roteiro_avulso = roteiro_avulso
        self.avulso = avulso
        self.custo_runware = custo_runware
        self.imagens_compativeis = imagens_compativeis
        self.origens_antigas = list(origens_antigas or [])
        self.remotion_ativo = remotion_ativo
        self.total_imagens_tomadas = total_imagens_tomadas
        self.imagens_desta_execucao: set[str] = set()

    # -- preparacao -----------------------------------------------------
    def invalidar_etapa_se_preciso(self) -> None:
        """Descarta a etapa concluida quando falta imagem ou recibo valido.

        No modo remotion_m4 so imagem-01.png existe nesta altura; nos demais,
        todas as imagens. A etapa invalidada leva junto os dependentes
        (legendas/render), como em `recuperacao.invalidar_dependentes`.
        """
        if not self.ct.tomadas:
            return
        estado = rec.carregar(self.pasta)
        if "imagens" not in estado["concluidas"]:
            return
        quantidade = (min(1, self.total_imagens_tomadas) if self.remotion_ativo
                      else self.total_imagens_tomadas)
        parciais = estado.get("imagens_parciais") or {}
        if not self.imagens_compativeis or any(
                (not imagem_valida(os.path.join(self.pasta, f"imagem-{i:02d}.png"))
                 or self._origem_do_disco(f"imagem-{i:02d}.png",
                                          os.path.join(self.pasta, f"imagem-{i:02d}.png"),
                                          parciais) is None)
                for i in range(1, quantidade + 1)):
            estado["concluidas"].remove("imagens")
            estado["saidas"].pop("imagens", None)
            rec.invalidar_dependentes(self.pasta, "imagens", estado)
            rec.salvar(self.pasta, estado)

    def _pode_reusar(self, nome: str, dest: str) -> bool:
        """Reuso por recibo exige o mesmo prompt efetivo no roteiro avulso."""
        return (self.roteiro_avulso is None
                or nome in self.imagens_desta_execucao
                or (self.imagens_compativeis and imagem_valida(dest)))

    def _parciais(self) -> dict:
        """Recibos de imagem lidos uma vez por operacao (nunca por imagem)."""
        parciais = rec.carregar(self.pasta).get("imagens_parciais")
        return parciais if isinstance(parciais, dict) else {}

    def _classificar_recibo(self, nome: str, dest: str,
                            parciais: dict) -> tuple[str, str | None]:
        """(situacao, origem) com `situacao` em `valido`, `divergente`,
        `invalido`, `ilegivel` ou `ausente`.

        So `ausente` (sem entrada de recibo para o nome) e o caso legado que
        pode herdar a origem do manifesto. `invalido` (recibo malformado),
        `ilegivel` (arquivo ausente ou hash ilegivel) e `divergente` (hash
        diferente do gravado) nunca herdam saida nem manifesto antigos:
        so o recibo valido prova a proveniencia.
        """
        if not isinstance(parciais, dict) or nome not in parciais:
            return "ausente", None
        recibo = parciais[nome]
        if not isinstance(recibo, dict) or not recibo.get("sha256"):
            return "invalido", None
        if not os.path.isfile(dest):
            return "ilegivel", None
        digest = _sha256_arquivo(dest)
        if digest is None:
            return "ilegivel", None
        if digest == recibo.get("sha256"):
            origem = recibo.get("origem")
            return "valido", str(origem) if origem else None
        return "divergente", None

    def _origem_do_disco(self, nome: str, dest: str,
                         parciais: dict | None = None) -> str | None:
        """Origem validada pelo hash do recibo; None se o arquivo mudou/sumiu."""
        if not os.path.isfile(dest):
            return None
        if parciais is None:
            parciais = self._parciais()
        situacao, origem = self._classificar_recibo(nome, dest, parciais)
        return origem if situacao == "valido" else None

    def _origem_do_manifesto(self, indice: int) -> str | None:
        if indice < len(self.origens_antigas):
            valor = self.origens_antigas[indice]
            return str(valor) if valor else None
        return None

    # -- producao -------------------------------------------------------
    def executar(self) -> dict:
        """Corpo da etapa `imagens` (remotion_m4 gera so a capa do frame 0)."""
        return self.gerar_lote(limite=1 if self.remotion_ativo else None)

    def gerar_lote(self, limite: int | None = None) -> dict:
        feitos: list[str] = []
        orig: list[str | None] = []
        pedidos: list[tuple[int, str, str, dict[str, object]]] = []
        parciais = self._parciais()
        if self.ct.tomadas:
            for cena in self.roteiro["cenas"]:
                for img in cena["imagens"]:
                    if limite is not None and len(feitos) >= limite:
                        break
                    dest = os.path.join(self.pasta, f"imagem-{len(feitos) + 1:02d}.png")
                    if str(img.get("tipo") or "") == "cartela":
                        texto = modelado_mod._texto_de_cartela(img.get("texto"))
                        if texto is not None:
                            capa_mod.desenhar_cartela(dest, texto)
                            rec.registrar_imagem(self.pasta, os.path.basename(dest), "cartela")
                            self.imagens_desta_execucao.add(os.path.basename(dest))
                            orig.append("cartela")
                            feitos.append(dest)
                            continue
                        # Cartela gravada antes da regra (longa ou com marca do viral):
                        # vira ilustracao comum, como `modelado.montar_roteiro` ja faz
                        # no roteiro novo. O dict fica coerente em memoria para o render
                        # nao marcar `estatico` nesta imagem.
                        img.pop("tipo", None)
                        img.pop("texto", None)
                        print(f"Cartela fora da regra vira ilustracao: "
                              f"{os.path.basename(dest)}", flush=True)
                    personagens = img.get("personagens") or ""
                    if self.roteiro_avulso is not None and isinstance(personagens, list):
                        personagens = ", ".join(personagens)
                    prompt = _prompt_da_imagem(
                        str(img["descricao"]), str(personagens), self.ct.nome,
                        avulso=self.avulso)
                    kwargs: dict[str, object] = (
                        _opcoes_imagem_avulsa(img, len(feitos) + 1)
                        if self.avulso else {})
                    negativo = img.get("negativo")
                    if negativo:
                        # Roteiro sem o campo mantem o payload identico (retomada
                        # de imagens ja pagas nao deve mudar por causa da novidade).
                        kwargs["negativo"] = str(negativo)
                    pedidos.append((len(feitos), prompt, dest, kwargs))
                    orig.append(None)
                    feitos.append(dest)
                if limite is not None and len(feitos) >= limite:
                    break
        else:
            for i, cena in enumerate(self.roteiro["cenas"], 1):
                dest = os.path.join(self.pasta, f"cena-{i:02d}.png")
                nome = os.path.basename(dest)
                situacao, origem = self._classificar_recibo(nome, dest, parciais)
                if situacao == "valido" and origem is not None and self._pode_reusar(nome, dest):
                    orig.append(origem)
                    feitos.append(dest)
                    continue
                # Recibo divergente, invalido ou ilegivel nunca herda
                # manifesto/saida antiga: cai na geracao abaixo. Sem recibo,
                # `--reaproveitar` preserva o legado (manifesto valido) e, na
                # falta dele, reusa o arquivo existente com origem desconhecida
                # em vez de pagar outra imagem.
                if self.reaproveitar and situacao == "ausente" and os.path.isfile(dest):
                    registrada = self._origem_do_manifesto(i - 1)
                    orig.append(registrada or ORIGEM_DESCONHECIDA)
                    feitos.append(dest)
                    continue
                prompt = _prompt_da_imagem(
                    str(cena["prompt_imagem"]), str(cena.get("personagens") or ""),
                    self.ct.nome)
                pedidos.append((len(feitos), prompt, dest, {}))
                orig.append(None)
                feitos.append(dest)
        pendentes = []
        for i, prompt, dest, kwargs in pedidos:
            nome = os.path.basename(dest)
            origem = self._origem_do_disco(nome, dest, parciais)
            if origem is not None and self._pode_reusar(nome, dest):
                orig[i] = origem
            else:
                pendentes.append((i, prompt, dest, kwargs))
        if not self.dry_run and os.getenv("RUNWARE_API_KEY"):
            # A inferencia Runware ja usa um slot; nao enfileire outras imagens
            # depois de esgotar a espera ou o orcamento da primeira falha.
            for i, prompt, dest, kwargs in pendentes:
                chamada: dict = dict(kwargs)
                if self.custo_runware is not None:
                    chamada["custo"] = self.custo_runware
                origem_gerada = minimax.gerar_imagem(
                    prompt, dest, dry_run=self.dry_run, **chamada)
                orig[i] = origem_gerada
                rec.registrar_imagem(self.pasta, os.path.basename(dest), origem_gerada,
                                     custo=self.custo_runware)
                self.imagens_desta_execucao.add(os.path.basename(dest))
        else:
            erro = None
            def _rodar_img(p: str, d: str, ch: dict) -> str:
                return minimax.gerar_imagem(p, d, dry_run=self.dry_run, **ch)
            with ThreadPoolExecutor(max_workers=4) as executor:
                futuros = {}
                for i, prompt, dest, kwargs in pendentes:
                    chamada = dict(kwargs)
                    if self.custo_runware is not None:
                        chamada["custo"] = self.custo_runware
                    futuros[executor.submit(
                        copy_context().run, _rodar_img,
                        prompt, dest, chamada)] = (i, dest)
                for futuro in as_completed(futuros):
                    i, dest = futuros[futuro]
                    try:
                        origem_gerada = futuro.result()
                        orig[i] = origem_gerada
                        # Ramo sem Runware (dry_run ou sem RUNWARE_API_KEY): não há cobrança
                        # nem leitura concorrente de `custo_runware` com workers em andamento.
                        rec.registrar_imagem(self.pasta, os.path.basename(dest),
                                             origem_gerada, custo=None)
                        self.imagens_desta_execucao.add(os.path.basename(dest))
                    except Exception as falha:
                        if erro is None:
                            erro = falha
            if erro is not None:
                raise erro
        return {"imagens": [os.path.basename(p) for p in feitos], "origens": orig}

    # -- resultado ------------------------------------------------------
    def _origem_registrada(self, nome: str, indice: int,
                           registradas: list | None,
                           parciais: dict) -> str:
        """Origem de uma imagem ja no disco: recibo, saida gravada ou manifesto.

        Nunca inventa valor: sem recibo valido e sem registro anterior devolve
        `desconhecida` (o verificador reprova) em vez de rotular a imagem com um
        provedor que nao a gerou. Recibo divergente, invalido ou ilegivel
        tambem devolve `desconhecida`: saida e manifesto antigos nao provam mais
        nada sobre esse byte e nao podem ser herdados.
        """
        situacao, origem = self._classificar_recibo(
            nome, os.path.join(self.pasta, nome), parciais)
        if situacao == "valido" and origem is not None:
            return origem
        if situacao == "ausente":
            if registradas and indice < len(registradas) and registradas[indice]:
                return str(registradas[indice])
            registrada = self._origem_do_manifesto(indice)
            if registrada is not None:
                return registrada
        return ORIGEM_DESCONHECIDA

    def resultado(self, img_saida) -> dict:
        """Monta `imagens` (caminhos) e `origens` a partir do checkpoint.

        A retomada de uma etapa ja concluida pode trazer a saida antiga sem
        `origens` (ou com menos itens que imagens): o recibo no disco e a
        fonte, e o manifesto do proprio episodio completa o que faltar. Recibo
        divergente, invalido ou ilegivel corta os dois fallbacks e a origem sai
        como `desconhecida`, que o verificador reprova. O checkpoint e lido uma
        vez so.
        """
        parciais = self._parciais()
        if img_saida and img_saida.get("imagens"):
            nomes = [os.path.basename(str(n)) for n in img_saida["imagens"]]
            registradas = img_saida.get("origens") or []
            origens = [self._origem_registrada(nome, i, registradas, parciais)
                       for i, nome in enumerate(nomes)]
        else:
            padrao = "imagem-*.png" if self.ct.tomadas else "cena-*.png"
            nomes = [os.path.basename(p) for p in
                     sorted(glob.glob(os.path.join(self.pasta, padrao)))]
            origens = [self._origem_registrada(nome, i, None, parciais)
                       for i, nome in enumerate(nomes)]
        return {"imagens": [os.path.join(self.pasta, n) for n in nomes],
                "origens": origens}
