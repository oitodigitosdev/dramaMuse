"""Imagens via Runware → MiniMax → Pixabay; dry-run usa placeholder local."""
from __future__ import annotations

import os
import math
import base64
import io
import re
import tempfile
import threading
import time
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageDraw

from . import recuperacao
from .custo import OrcamentoEsgotado
from .utils import executar_http, redigir, sem_bearer, verificar_http

W, H = 1080, 1920
# A Runware corta `positivePrompt` neste tamanho; o prompt final do episodio
# (`estilo_xilogravura.prompt_final`) tem que caber inteiro.
LIMITE_PROMPT = 2000
_SLOT_INFERENCIA_RUNWARE = threading.Lock()
_agora = time.monotonic
# Ultima conta Runware que respondeu; a proxima imagem comeca por ela.
_indice_runware = 0


def chaves_runware() -> tuple[str, ...]:
    """Contas Runware configuradas (KEY, KEY_2), sem vazias nem repetidas."""
    chaves: list[str] = []
    for nome in ("RUNWARE_API_KEY", "RUNWARE_API_KEY_2"):
        chave = sem_bearer(os.getenv(nome, ""))
        if chave and chave not in chaves:
            chaves.append(chave)
    return tuple(chaves)


def _chaves_da_conta(key: str | Sequence[str]) -> tuple[str, ...]:
    brutas = (key,) if isinstance(key, str) else key
    return tuple(dict.fromkeys(bruta for bruta in brutas if bruta))


class RunwareOcupada(requests.HTTPError):
    """Reservas do provedor não liberaram após a espera limitada."""


class RunwarePromptRecusado(requests.HTTPError):
    """Runware recusou o prompt por conteudo sensivel: repetir igual nunca passa."""


class DownloadImagemFalhou(recuperacao.Permanente):
    """O POST pago foi aceito e so o download falhou.

    Repetir o POST custaria outra imagem e trocar de provedor pagaria duas vezes
    pelo mesmo erro, entao esta falha nunca aciona fallback nem prompt suavizado.
    Estende `recuperacao.Permanente`: `recuperacao.executar` nao repete a etapa
    inteira (e o POST) so porque o GET final falhou.
    """


TENTATIVAS_GET = 3
PAUSA_GET_S = 0.25
_dormir = time.sleep


def _status_transitorio(status: int) -> bool:
    """408/429/5xx merecem um GET curto de novo; 4xx permanente nao."""
    return status in (408, 429) or 500 <= status <= 599


def _baixar_imagem(url: str, servico: str, destino: str) -> str:
    """Baixa a URL paga com no maximo 3 GET; nunca repete o POST aceito.

    Cada GET passa por `executar_http` (servico/orcamento/redirect recusado e
    sigilo). So timeout/conexao transitoria (SSL nao) e 408/429/5xx repetem,
    com pausa curta entre tentativas. Mensagens carregam so tipo/status e
    `URL=***`; a gravacao atomica de `_gravar_imagem` fica fora do retry.
    """
    conteudo = None
    for tentativa in range(1, TENTATIVAS_GET + 1):
        ultima = tentativa == TENTATIVAS_GET
        try:
            img = executar_http(requests.get, url, timeout=180, _servico=servico)
        except requests.exceptions.SSLError as erro:
            raise DownloadImagemFalhou(
                f"download {servico}: falha SSL ({type(erro).__name__}) URL=***") from None
        except (requests.Timeout, requests.ConnectionError) as erro:
            if ultima:
                raise DownloadImagemFalhou(
                    f"download {servico} falhou apos {tentativa} GETs "
                    f"({type(erro).__name__}) URL=***") from None
            _dormir(PAUSA_GET_S)
            continue
        except requests.RequestException as erro:
            # Redirecionamento recusado e demais erros de pedido: permanente.
            raise DownloadImagemFalhou(
                f"download {servico} recusado ({type(erro).__name__}) URL=***") from None
        status = getattr(img, "status_code", 200)
        if not isinstance(status, int):
            status = 200
        if _status_transitorio(status) and not ultima:
            _dormir(PAUSA_GET_S)
            continue
        try:
            verificar_http(img)
        except requests.HTTPError:
            raise DownloadImagemFalhou(
                f"download {servico} recusado (HTTP {status}) URL=***") from None
        try:
            conteudo = img.content
        except (requests.Timeout, requests.ConnectionError) as erro:
            if ultima:
                raise DownloadImagemFalhou(
                    f"download {servico} interrompido apos {tentativa} GETs "
                    f"({type(erro).__name__}) URL=***") from None
            _dormir(PAUSA_GET_S)
            continue
        except requests.RequestException as erro:
            raise DownloadImagemFalhou(
                f"download {servico} recusado ({type(erro).__name__}) URL=***") from None
        break
    if conteudo is None:
        raise DownloadImagemFalhou(f"download {servico} sem corpo URL=***")
    try:
        return _gravar_imagem(conteudo, destino)
    except Exception as erro:
        raise DownloadImagemFalhou(
            f"imagem baixada invalida ({type(erro).__name__}) URL=***") from None


# A recusa por menor + nudez e deterministica; o retry tira a marca e a clausula.
_CLAUSULAS_RECUSADAS = frozenset({"fully clothed", "no nudity"})
_IDADE_NO_PROMPT = re.compile(r"\b\d{1,3}[- ]year[- ]old\b[ \t]*", re.I)
_MENOR_NO_PROMPT = re.compile(
    r"\b(?:teenage\s+boys|teenage\s+girls|teenage\s+boy|teenage\s+girl"
    r"|teen\s+boys|teen\s+girls|teen\s+boy|teen\s+girl"
    r"|teenagers|teenager|teenage|teens|teen|children|child|kids|kid|boys|boy|girls|girl)\b",
    re.I)
_SUAVIZAR_TROCA = {
    "teenage boys": "young men", "teen boys": "young men",
    "teenage boy": "young man", "teen boy": "young man",
    "teenage girls": "young women", "teen girls": "young women",
    "teenage girl": "young woman", "teen girl": "young woman",
    "teenagers": "young people", "teens": "young people",
    "teenager": "young person", "teenage": "young", "teen": "young person",
    "children": "young people", "child": "young person",
    "kids": "young people", "kid": "young person",
    "boys": "young men", "boy": "young man",
    "girls": "young women", "girl": "young woman",
}


def _trocar_menor(achado: re.Match[str]) -> str:
    alvo = _SUAVIZAR_TROCA[" ".join(achado.group(0).lower().split())]
    if achado.group(0)[:1].isupper():
        return alvo[:1].upper() + alvo[1:]
    return alvo


def suavizar_prompt(prompt: str) -> str:
    """Tira marca de menor e clausula de nudez que a Runware recusa sempre."""
    partes = prompt.split(",")
    mantidas = [parte for parte in partes
                if parte.strip().casefold() not in _CLAUSULAS_RECUSADAS]
    texto = (",".join(mantidas).strip() if len(mantidas) != len(partes) else prompt)
    texto = _IDADE_NO_PROMPT.sub("", texto)
    texto = _MENOR_NO_PROMPT.sub(_trocar_menor, texto)
    return re.sub(r"[ \t]+,", ",", texto) if texto != prompt else prompt


def _placeholder(texto: str, destino: str) -> str:
    img = Image.new("RGB", (W, H), (8, 8, 14))
    d = ImageDraw.Draw(img)
    d.rectangle([60, 760, W - 60, 1160], outline=(120, 20, 20), width=4)
    d.text((90, 900), texto[:38], fill=(220, 220, 220))
    img.save(destino)
    return destino


def gerar_imagem(prompt: str, destino: str, dry_run: bool = False,
                 seed: int | None = None,
                 subject_reference: str | list[dict] | None = None, *,
                 referencia: str | None = None, width: int = 768, height: int = 1344,
                 model: str | None = None, custo: dict | None = None,
                 negativo: str | None = None) -> str:
    """Grava a imagem em `destino` e devolve a origem: runware, minimax, pixabay ou placeholder."""
    key = sem_bearer(os.getenv("MINIMAX_API_KEY", ""))
    base = os.getenv("MINIMAX_BASE", os.getenv("MINIMAX_BASE_URL", "https://api.minimax.io/v1")).rstrip("/")
    minimax_model = os.getenv("MINIMAX_MODEL", os.getenv("MINIMAX_IMAGE_MODEL", "image-01"))
    if dry_run:
        _placeholder(prompt, destino)
        return "placeholder"
    runware_chaves = chaves_runware()
    # Com uma conta so a chamada segue com a string, como antes.
    runware_key: str | tuple[str, ...] = (runware_chaves[0] if len(runware_chaves) == 1
                                          else runware_chaves)
    if model is not None:
        if not runware_chaves:
            raise RuntimeError("RUNWARE_API_KEY ausente para modelo travado")
        opcoes: dict[str, Any] = {"seed": seed, "width": width, "height": height,
                                  "referencia": referencia, "custo": custo}
        if negativo:
            opcoes["negativo"] = negativo
        try:
            _gerar_runware(prompt, destino, key=runware_key, model=model, **opcoes)
        except RunwarePromptRecusado:
            suavizado = suavizar_prompt(prompt)
            if suavizado == prompt:
                raise
            print("Runware recusou o prompt (sensitiveContentDetected); "
                  "tentando de novo com o prompt suavizado", flush=True)
            _gerar_runware(suavizado, destino, key=runware_key, model=model, **opcoes)
        return "runware"
    if runware_chaves:
        modelos = (os.getenv("RUNWARE_MODEL", "runware:400@2"),
                   os.getenv("RUNWARE_FALLBACK_MODEL", "runware:400@4"))
        falha_runware = ""
        for modelo in modelos:
            try:
                kwargs: dict[str, Any] = {"custo": custo} if custo is not None else {}
                if negativo:
                    kwargs["negativo"] = negativo
                _gerar_runware(prompt, destino, key=runware_key, model=modelo, seed=seed, **kwargs)
                return "runware"
            except (OrcamentoEsgotado, RunwareOcupada, DownloadImagemFalhou):
                raise
            except RunwarePromptRecusado as recusa:
                falha: Exception = recusa
                suavizado = suavizar_prompt(prompt)
                if suavizado != prompt:
                    print("Runware recusou o prompt (sensitiveContentDetected); "
                          "tentando de novo com o prompt suavizado", flush=True)
                    try:
                        _gerar_runware(suavizado, destino, key=runware_key, model=modelo,
                                       seed=seed, **kwargs)
                        return "runware"
                    except (OrcamentoEsgotado, RunwareOcupada, DownloadImagemFalhou):
                        raise
                    except Exception as novo_erro:
                        falha = novo_erro
                falha_runware = redigir(str(falha))
                print(f"Runware falhou ({type(falha).__name__}: {falha_runware[:120]}), "
                      "tentando o proximo provedor...", flush=True)
            except Exception as erro:
                falha_runware = redigir(str(erro))
                print(f"Runware falhou ({type(erro).__name__}: {falha_runware[:120]}), "
                      "tentando o proximo provedor...", flush=True)
        if not key:
            raise RuntimeError(f"Runware falhou nos dois modelos; MINIMAX_API_KEY ausente: "
                               f"{falha_runware}") from None
    if not key:
        raise RuntimeError("MINIMAX_API_KEY ausente: sem --dry-run as imagens exigem RUNWARE_API_KEY ou MiniMax")
    try:
        _gerar_minimax(prompt, destino, base, minimax_model, key,
                       seed=seed, subject_reference=subject_reference)
        return "minimax"
    except (OrcamentoEsgotado, DownloadImagemFalhou):
        raise
    except Exception as e:
        print(f"MiniMax falhou ({type(e).__name__}: {redigir(str(e))[:120]}), "
              "tentando Pixabay...", flush=True)
        try:
            from . import pixabay
            pixabay.buscar_imagem(prompt, destino, seed=destino)
            return "pixabay"
        except OrcamentoEsgotado:
            raise
        except Exception as e2:
            raise RuntimeError(
                redigir(f"MiniMax e Pixabay falharam: {e} / {e2}")) from None


def _reserva_ocupada(resposta: requests.Response) -> tuple[bool, bool]:
    """(ocupada, concorrencia) com a mesma deteccao de reserva/sobrecarga de antes."""
    try:
        corpo = resposta.json()
        erros = corpo.get("errors", []) if isinstance(corpo, dict) else []
        concorrencia = (resposta.status_code == 400 and len(erros) == 1
                        and erros[0].get("code") == "concurrentRequestLimitExceeded")
        sobrecarga = (resposta.status_code == 429 and len(erros) == 1
                      and erros[0].get("code") == "serviceOverloaded")
        return concorrencia or sobrecarga, concorrencia
    except (ValueError, TypeError, AttributeError):
        return False, False


def _prompt_recusado(resposta: requests.Response) -> bool:
    """A Runware bloqueia o prompt por conteudo sensivel de forma deterministica."""
    try:
        corpo = resposta.json()
        erros = corpo.get("errors") if isinstance(corpo, dict) else None
    except (ValueError, TypeError, AttributeError):
        return False
    if not isinstance(erros, list):
        return False
    return any(isinstance(item, dict) and item.get("code") == "sensitiveContentDetected"
               for item in erros)


def _diagnostico_runware(resposta: requests.Response) -> str:
    """Le so code, message, taskUUID e parameter. Nunca o corpo bruto."""
    try:
        corpo = resposta.json()
    except (ValueError, UnicodeError):
        return "diagnostico Runware indisponivel: JSON invalido"
    erros = corpo.get("errors") if isinstance(corpo, dict) else None
    if not isinstance(erros, list) or not erros:
        return "diagnostico Runware indisponivel: sem errors"
    partes = []
    for item in erros:
        if not isinstance(item, dict):
            continue
        campos = []
        for nome in ("taskUUID", "code", "parameter", "message"):
            valor = item.get(nome)
            if isinstance(valor, str) and valor.strip():
                campos.append(f"{nome}={' '.join(redigir(valor).split())[:160]}")
        if campos:
            partes.append(" ".join(campos))
    if not partes:
        return "diagnostico Runware indisponivel: sem errors"
    return " | ".join(partes)[:300]


def _post_runware(payload: dict[str, Any], key: str | Sequence[str], *, timeout: int = 180,
                  esperas: tuple[float, ...] = (5, 15, 30, 60, 60, 60)) -> requests.Response:
    """Envia um payload Runware rotacionando contas e retentando a reserva.

    Mesmo cliente, mesma cadencia de espera e mesmos avisos de `_gerar_runware`;
    qualquer tarefa Runware (imagem, remocao de fundo) passa por aqui. `timeout`
    e `esperas` permitem que a remocao de fundo opcional use um POST curto sem a
    espera longa da reserva.
    """
    global _indice_runware
    chaves = _chaves_da_conta(key)
    if not chaves:
        raise RuntimeError("RUNWARE_API_KEY ausente para a requisicao Runware")
    total = len(chaves)
    primeira = _indice_runware % total
    inicio = _agora()
    espera_acumulada = 0.0
    resposta: requests.Response | None = None
    for tentativa, espera in enumerate(esperas, 1):
        limite = 3
        resposta_ocupada: requests.Response | None = None
        for passo in range(total):
            indice = (primeira + passo) % total
            resposta = None
            resposta = executar_http(
                requests.post, os.getenv("RUNWARE_BASE", "https://api.runware.ai/v1"),
                headers={"Authorization": f"Bearer {chaves[indice]}"}, json=[payload],
                timeout=timeout, _servico="runware")
            ocupada, concorrencia = _reserva_ocupada(resposta)
            if not ocupada and resposta.ok:
                _indice_runware = indice
                break
            if not ocupada and _prompt_recusado(resposta):
                # Recusa do prompt e deterministica: trocar de conta ou esperar nao ajuda.
                break
            if not ocupada and passo + 1 >= total:
                if total > 1:
                    print(f"Runware conta {indice + 1} recusou (HTTP "
                          f"{resposta.status_code})", flush=True)
                if resposta_ocupada is not None:
                    # Uma conta so ocupada nesta rodada: espera por ela em vez de falhar.
                    ocupada, resposta = True, resposta_ocupada
                break
            if not ocupada:
                # Conta com erro (ex.: 401) nao trava as outras nem vira a preferida.
                print(f"Runware conta {indice + 1} recusou (HTTP "
                      f"{resposta.status_code}); tentando a conta "
                      f"{(indice + 1) % total + 1}", flush=True)
                continue
            resposta_ocupada = resposta
            if not concorrencia:
                # A rodada tolera o limite mais paciente entre as contas.
                limite = 6
            if passo + 1 < total:
                print(f"Runware conta {indice + 1} ocupada; tentando a conta "
                      f"{(indice + 1) % total + 1}", flush=True)
        if not ocupada:
            if tentativa > 1 and resposta is not None and resposta.ok:
                # Mede a curva de liberacao da reserva (sem timestamp do job).
                print(f"Runware liberou na tentativa {tentativa} apos "
                      f"{_agora() - inicio:.1f}s", flush=True)
            break
        if tentativa >= limite:
            raise RunwareOcupada(
                f"Runware ocupada apos {tentativa} tentativas; "
                f"{_diagnostico_runware(resposta)}", response=resposta)
        if tentativa >= len(esperas):
            # Sem proxima tentativa configurada (remocao de fundo opcional):
            # devolve a resposta e deixa o chamador tratar o erro.
            break
        print(f"Runware temporariamente ocupada; aguardando {espera}s "
              f"antes da tentativa {tentativa + 1}/{limite} "
              f"(requisicoes em {_agora() - inicio - espera_acumulada:.1f}s; "
              f"espera acumulada {espera_acumulada:.0f}s)", flush=True)
        time.sleep(espera)
        espera_acumulada += espera
    assert resposta is not None
    return resposta


def _gerar_runware(prompt: str, destino: str, key: str | Sequence[str], model: str,
                   seed: int | None = None, custo: dict | None = None,
                   width: int = 768, height: int = 1344,
                   referencia: str | None = None,
                   negativo: str | None = None) -> str:
    """Grava a imagem; `custo`, se passado, recebe `usd` do `data[0]["cost"]`.

    `key` aceita uma conta ou varias: a ocupada passa a vez para a proxima sem
    dormir, e a espera so acontece quando todas recusam na mesma rodada.
    """
    with _SLOT_INFERENCIA_RUNWARE:
        acumulador = custo is not None and "imagens" in custo
        if acumulador and custo is not None:
            from .estilo_xilogravura import CUSTO_ESTIMADO_USD
            teto = custo["teto_usd"]
            previsao = max(CUSTO_ESTIMADO_USD, custo.get("maior_custo_usd", 0.0))
            if (teto is not None and custo["real_usd"] + custo["estimado_usd"]
                    + previsao > teto + 1e-12):
                raise OrcamentoEsgotado("teto --teto-usd atingido antes da requisicao Runware")
        payload = {
            "taskType": "imageInference", "taskUUID": str(uuid.uuid4()),
            "positivePrompt": prompt[:LIMITE_PROMPT], "model": model,
            "width": width, "height": height, "numberResults": 1,
            "outputFormat": "JPG", "outputType": "URL", "includeCost": True,
        }
        if seed is not None and int(seed) > 0:
            payload["seed"] = int(seed)
        if negativo:
            payload["negativePrompt"] = negativo[:2000]
        if referencia:
            payload["inputs"] = {"referenceImages": [referencia]}
        valor = None
        resposta: requests.Response | None = None
        try:
            resposta = _post_runware(payload, key)
            try:
                item_custo = resposta.json()["data"][0]
                candidato = item_custo.get("cost")
                if (isinstance(candidato, (int, float)) and not isinstance(candidato, bool)
                        and math.isfinite(candidato) and candidato >= 0):
                    valor = float(candidato)
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                pass
        except RunwareOcupada as erro:
            # A recusa de reserva nao e cobrada: o recibo nao soma estimativa.
            resposta = erro.response
            raise
        except OrcamentoEsgotado:
            acumulador = False
            raise
        finally:
            if acumulador and custo is not None and (
                valor is not None or resposta is None or resposta.ok
            ):
                categoria = "real_usd" if valor is not None else "estimado_usd"
                quantia = valor if valor is not None else previsao
                custo[categoria] += quantia
                if valor is not None:
                    custo["maior_custo_usd"] = max(custo.get("maior_custo_usd", 0.0), valor)
                por_imagem = custo["imagens"].setdefault(
                    os.path.basename(destino), {"real_usd": 0.0, "estimado_usd": 0.0})
                por_imagem[categoria] += quantia
        try:
            verificar_http(resposta)
        except requests.HTTPError as erro:
            mensagem = f"{erro} | modelo={redigir(model)} | {_diagnostico_runware(resposta)}"
            tipo = RunwarePromptRecusado if _prompt_recusado(resposta) else requests.HTTPError
            raise tipo(mensagem, response=resposta) from None
        corpo = resposta.json()
        try:
            item = corpo["data"][0]
            url = item["imageURL"]
        except (KeyError, IndexError, TypeError):
            item, url = None, None
        if not isinstance(url, str) or not url:
            raise RuntimeError(f"Resposta Runware sem URL de imagem: {redigir(str(corpo))[:300]}")
        if custo is not None and not acumulador and isinstance(item, dict):
            valor = item.get("cost")
            if (isinstance(valor, (int, float)) and not isinstance(valor, bool)
                    and math.isfinite(valor) and valor >= 0):
                custo["usd"] = float(valor)
        return _baixar_imagem(url, "runware", destino)


BG_MODEL_PADRAO = "runware:112@5"
LIMIAR_ALFA_BG = 128
COBERTURA_MAXIMA_BG = 0.97
# A remocao de fundo e opcional: POST curto e sem espera longa de reserva.
TEMPO_REMOCAO_FUNDO_S = 60
CUSTO_ESTIMADO_REMOCAO_USD = 0.0006


def custo_estimado_remocao_usd() -> float:
    """Custo estimado de um removeBackground, sobrescrito por variavel de ambiente."""
    bruto = os.getenv("RUNWARE_BG_CUSTO_ESTIMADO_USD", "").strip()
    try:
        valor = float(bruto)
    except ValueError:
        return CUSTO_ESTIMADO_REMOCAO_USD
    return valor if math.isfinite(valor) and valor >= 0 else CUSTO_ESTIMADO_REMOCAO_USD


def _conteudo_imagem_runware(item: dict[str, Any]) -> bytes:
    """Bytes do PNG devolvido pela Runware, em qualquer um dos formatos aceitos."""
    uri = item.get("imageDataURI")
    if isinstance(uri, str) and uri.startswith("data:") and "," in uri:
        return base64.b64decode(uri.split(",", 1)[1])
    dados = item.get("imageBase64Data")
    if isinstance(dados, str) and dados:
        return base64.b64decode(dados)
    url = item.get("imageURL")
    if isinstance(url, str) and url:
        resposta = executar_http(requests.get, url, timeout=180, _servico="runware")
        verificar_http(resposta)
        return resposta.content
    raise RuntimeError("Resposta Runware sem imagem de fundo removido")


def _gravar_rgba(imagem: Image.Image, destino: str | Path) -> str:
    """Grava o PNG RGBA de forma atomica, como `_gravar_imagem`."""
    temporario = None
    try:
        with tempfile.NamedTemporaryFile(dir=os.path.dirname(os.path.abspath(destino)),
                                         suffix=".part", delete=False) as f:
            temporario = f.name
            imagem.save(f, "PNG")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporario, destino)
    finally:
        if temporario and os.path.exists(temporario):
            os.unlink(temporario)
    return str(destino)


def _registrar_custo_runware(custo: dict | None, valor: object, destino: str | Path,
                             tarefa: str = "removeBackground") -> None:
    """Registra o custo do recorte no mesmo formato do acumulador de `_gerar_runware`.

    Sem `cost` valido na resposta OK, entra a estimativa (`CUSTO_ESTIMADO_REMOCAO_USD`)
    em `estimado_usd`, como `_gerar_runware` faz. `tarefa` rotula a entrada por
    imagem (ex.: "removeBackground") para separar a remocao de fundo das imagens
    geradas por `imageInference` no custo do episodio.
    """
    if custo is None:
        return
    if (isinstance(valor, (int, float)) and not isinstance(valor, bool)
            and math.isfinite(valor) and valor >= 0):
        real: float | None = float(valor)
    else:
        real = None
    if "imagens" in custo:
        if real is not None:
            categoria, quantia = "real_usd", real
            custo["maior_custo_usd"] = max(custo.get("maior_custo_usd", 0.0), quantia)
        else:
            categoria, quantia = "estimado_usd", custo_estimado_remocao_usd()
        custo[categoria] = custo.get(categoria, 0.0) + quantia
        por_imagem = custo["imagens"].setdefault(
            os.path.basename(str(destino)), {"real_usd": 0.0, "estimado_usd": 0.0})
        por_imagem[categoria] += quantia
        if tarefa:
            por_imagem["tarefa"] = tarefa
    elif real is not None:
        custo["usd"] = real


def _abrir_png_rgba(conteudo: bytes) -> Image.Image:
    """Decodifica o PNG do BiRefNet e exige canal alfa com sujeito visivel.

    Presenca e cobertura do sujeito usam o mesmo `LIMIAR_ALFA_BG` da mascara,
    para nao aceitar um alfa fraco (abaixo do limiar) como sujeito.
    """
    try:
        with Image.open(io.BytesIO(conteudo)) as imagem:
            tem_alfa = imagem.mode in ("RGBA", "LA", "PA") or "transparency" in imagem.info
            if not tem_alfa:
                raise RuntimeError("PNG sem alfa na remocao de fundo")
            rgba = imagem.convert("RGBA")
    except RuntimeError:
        raise
    except (OSError, ValueError) as erro:
        raise RuntimeError(f"PNG invalido na remocao de fundo: {erro}") from None
    alfa = rgba.getchannel("A")
    binaria = alfa.point(lambda v: 255 if v >= LIMIAR_ALFA_BG else 0)
    if binaria.getbbox() is None:
        raise RuntimeError("alfa vazio na remocao de fundo")
    largura, altura = rgba.size
    cobertura = binaria.histogram()[255] / float(max(1, largura * altura))
    if cobertura > COBERTURA_MAXIMA_BG:
        raise RuntimeError(
            f"alfa cobre {cobertura:.1%} do quadro na remocao de fundo (esperado < "
            f"{COBERTURA_MAXIMA_BG:.0%})")
    return rgba


def _post_pode_ter_sido_cobrado(erro: BaseException | None) -> bool:
    """True quando o POST saiu e o provedor pode ter recebido o pedido.

    Seguro por padrao: depois que o POST foi tentado, qualquer desfecho
    duvidoso conta como possivel cobranca. So ficam de fora as falhas que
    comprovadamente acontecem antes do envio: erros de preparacao do requests
    (URL invalida, esquema/cabecalho ausentes, timeout de conexao) e falha de
    resolucao de nome (DNS). Resposta truncada, resposta sem `cost` e timeout
    de leitura somam; sem excecao (resposta OK sem `cost`) tambem.
    """
    if erro is None:
        return True
    if isinstance(erro, (requests.exceptions.ConnectTimeout,
                         requests.exceptions.InvalidURL,
                         requests.exceptions.MissingSchema,
                         requests.exceptions.InvalidSchema,
                         requests.exceptions.InvalidHeader,
                         requests.exceptions.URLRequired)):
        return False
    if isinstance(erro, requests.exceptions.ConnectionError):
        # Conexao caiu depois do envio deixa a duvida; DNS falhou antes de sair.
        return not _falha_de_resolucao(erro)
    return True


def _falha_de_resolucao(erro: BaseException) -> bool:
    """Detecta erro de DNS no encadeamento do ConnectionError do requests."""
    visto: set[int] = set()
    atual: BaseException | None = erro
    while atual is not None and id(atual) not in visto:
        visto.add(id(atual))
        tipo = type(atual).__name__
        if "NameResolution" in tipo:
            return True
        if "Failed to resolve" in str(atual):
            return True
        atual = atual.__cause__ or atual.__context__
    return False


def remover_fundo_runware(origem: str | Path, destino: str | Path, key: str | Sequence[str],
                          custo: dict | None = None) -> str | None:
    """Remove o fundo de um PNG com o BiRefNet da Runware e grava RGBA em `destino`.

    Reaproveita a rotacao de contas de `_gerar_runware`; o modelo vem de
    RUNWARE_BG_MODEL. A tarefa e opcional: usa POST curto (`TEMPO_REMOCAO_FUNDO_S`)
    sem a espera longa da reserva. Pede `outputType: base64Data` (o parse de URL
    e dataURI continua como reserva). Falha com RuntimeError quando a resposta nao
    traz um PNG com alfa utilizavel, para o chamador cair no recorte local.
    Quando o teto do episodio nao comporta a estimativa da remocao, devolve
    `None` sem chamar a Runware (o chamador segue no flood-fill, sem erro).

    Se o POST saiu e falhou sem resposta conclusiva (timeout de leitura,
    conexao caiu depois do envio ou resposta OK sem `cost`), a remocao pode ter
    sido cobrada: a estimativa entra em `estimado_usd` antes de propagar a
    excecao, para o teto do proximo POST enxergar o gasto possivel, como
    `_gerar_runware` faz. Falhas de preparacao (URL invalida, esquema ausente,
    timeout de conexao, DNS) nao somam nada.
    """
    if custo is not None and "imagens" in custo:
        teto = custo.get("teto_usd")
        if (teto is not None
                and custo.get("real_usd", 0.0) + custo.get("estimado_usd", 0.0)
                + custo_estimado_remocao_usd() > teto + 1e-12):
            return None
    modelo = os.getenv("RUNWARE_BG_MODEL", "").strip() or BG_MODEL_PADRAO
    with open(origem, "rb") as arquivo:
        dados = arquivo.read()
    payload: dict[str, Any] = {
        "taskType": "removeBackground", "taskUUID": str(uuid.uuid4()),
        "model": modelo,
        "inputs": {"image": "data:image/png;base64," + base64.b64encode(dados).decode("ascii")},
        "outputFormat": "PNG", "outputType": "base64Data", "includeCost": True,
    }
    with _SLOT_INFERENCIA_RUNWARE:
        resposta: requests.Response | None = None
        registrado = False
        post_tentado = False
        erro_envio: BaseException | None = None
        try:
            post_tentado = True
            resposta = _post_runware(
                payload, key, timeout=TEMPO_REMOCAO_FUNDO_S, esperas=(0,))
            verificar_http(resposta)
            try:
                item = resposta.json()["data"][0]
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                raise RuntimeError(
                    f"Resposta Runware sem dados de fundo removido: "
                    f"{redigir(str(resposta.text))[:300]}") from None
            if not isinstance(item, dict):
                raise RuntimeError("Resposta Runware de fundo removido sem item de imagem")
            _registrar_custo_runware(custo, item.get("cost"), destino)
            registrado = True
            imagem = _abrir_png_rgba(_conteudo_imagem_runware(item))
        except BaseException as erro:
            erro_envio = erro
            raise
        finally:
            # O POST pode ter sido aceito e cobrado mesmo sem resposta
            # conclusiva (timeout de leitura, conexao caiu depois do envio,
            # resposta truncada ou resposta OK sem `cost`): a estimativa entra
            # antes de propagar a excecao para o teto do proximo POST enxergar
            # o gasto possivel. Falha de preparacao (URL invalida, DNS,
            # ConnectTimeout) nao chegou ao provedor e nao soma; resposta nao
            # OK tambem nao.
            if (post_tentado and not registrado and custo is not None
                    and (resposta is None or resposta.ok)
                    and _post_pode_ter_sido_cobrado(erro_envio)):
                _registrar_custo_runware(custo, None, destino)
    return _gravar_rgba(imagem, destino)


def _gerar_minimax(prompt: str, destino: str, base: str, model: str, key: str,
                   seed: int | None = None,
                   subject_reference: str | list[dict] | None = None,
                   aspect: str = "9:16") -> str:
    # Endpoint e formato conforme API MiniMax image-01.
    payload: dict[str, object] = {
        "model": model, "prompt": prompt, "aspect_ratio": aspect,
        "response_format": "url", "n": 1, "prompt_optimizer": True,
    }
    if seed is not None:
        payload["seed"] = seed
    if subject_reference is not None:
        payload["subject_reference"] = (
            [{"type": "character", "image_file": subject_reference}]
            if isinstance(subject_reference, str) else subject_reference)
    r = executar_http(requests.post,
        f"{base}/image_generation",
        headers={"Authorization": f"Bearer {key}"},
        json=payload,
        timeout=180,
     _servico="minimax")
    verificar_http(r)
    corpo = r.json()
    url = None
    for caminho in (["images"], ["data", "image_urls"], ["data", "urls"]):
        no = corpo
        try:
            for k in caminho:
                no = no[k]
            if isinstance(no, list) and no:
                url = no[0]["url"] if isinstance(no[0], dict) else no[0]
                break
        except (KeyError, TypeError):
            continue
    if not url:
        raise RuntimeError(f"Resposta MiniMax sem URL de imagem: {redigir(str(corpo))[:300]}")
    return _baixar_imagem(url, "minimax", destino)


def _gravar_imagem(conteudo: bytes, destino: str) -> str:
    """Valida o download antes de substituir uma imagem existente."""
    temporario = None
    try:
        with tempfile.NamedTemporaryFile(dir=os.path.dirname(os.path.abspath(destino)),
                                         suffix=".part", delete=False) as f:
            temporario = f.name
            f.write(conteudo)
            f.flush()
            os.fsync(f.fileno())
        with Image.open(temporario) as imagem:
            imagem.verify()
        os.replace(temporario, destino)
    finally:
        if temporario and os.path.exists(temporario):
            os.unlink(temporario)
    return destino
