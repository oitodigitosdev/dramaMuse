"""Utilidades pequenas e testaveis."""
import math
import os
import re
import time
import unicodedata
from collections.abc import Callable, Iterator
from urllib.parse import quote, quote_plus, urlsplit

import requests


_SECRETO_NO_NOME = re.compile(r"_API_KEY(?:_\d+)?$|_(?:TOKEN|SECRET)$")

# POSTs de geracao paga que deixam recibo no ledger do episodio. O M4 tem
# registro proprio (inclusive atualizacao de status pelo parser) e nao entra
# aqui; GETs de download e servicos fora de geracao tambem ficam de fora.
_ETAPAS_GASTO_HTTP = {
    "runware": "imagens",
    "minimax": "imagens",
    "llm": "roteiro",
    "jev": "julgamento",
    "tts_gemini": "narracao",
    "qa_estilo": "qa_estilo",
}


def _regra_do_nome(nome: str) -> tuple[bool, bool]:
    """Classifica a variavel: (regra antiga, regra nova). As antigas nao filtram valor."""
    antiga = bool(_SECRETO_NO_NOME.search(nome)) or nome.startswith(("BUFFER_", "CLOUDINARY_"))
    elevado = nome.upper()
    nova = (elevado.endswith(("_KEY", "_KEY_ID", "_WEBHOOK", "_PASSWORD"))
            or "SECRET" in elevado or "TOKEN" in elevado)
    return antiga, nova


def _valor_da_regra_nova(valor: str) -> bool:
    """Regra nova ignora valor curto, puramente numerico ou booleano."""
    limpo = valor.strip().lower()
    return len(limpo) >= 8 and not limpo.isdigit() and limpo not in {"true", "false"}


def redigir(texto: str) -> str:
    """Oculta credenciais do ambiente e formatos conhecidos em mensagens de erro."""
    valores = set()
    for nome, valor in os.environ.items():
        antiga, nova = _regra_do_nome(nome)
        if not (antiga or nova) or (nova and not antiga and not _valor_da_regra_nova(valor)):
            continue
        for segredo in (valor, sem_bearer(valor)):
            if segredo:
                valores.update((segredo, quote(segredo, safe=""), quote_plus(segredo)))
    if valores:
        padrao = "|".join(re.escape(v) for v in sorted(valores, key=len, reverse=True))
        texto = re.sub(padrao, "***", texto)
    texto = re.sub(r"\b(?:sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}|AIza[A-Za-z0-9_-]{35}|"
                   r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)", "***", texto)
    texto = re.sub(r"(?i)(\bBearer\s+)[^\s\"'&,;<>]+", r"\1***", texto)
    return re.sub(r"(?i)(\b(?:[A-Z0-9_]*api[_-]?key|[A-Z0-9_]*token|"
                  r"[A-Z0-9_]*secret|key|signature)[\"']?\s*[:=]\s*[\"']?)"
                  r"[^\s\"'&,;}<>]+", r"\1***", texto)


def executar_http(requisicao: Callable[..., requests.Response], *args, **kwargs) -> requests.Response:
    """Oculta credenciais nas falhas anteriores a uma resposta HTTP.

    POSTs de geracao paga deixam um recibo por tentativa no ledger do episodio
    quando ha contexto de gastos ativo. O recibo sai antes do parser e sem
    texto livre (nem URL, chave ou erro); resposta em stream nao tem o corpo
    consumido e os GETs/M4 continuam intocados.
    """
    from .custo import reservar
    servico = kwargs.pop("_servico", "http")
    reservar(servico)
    etapa = _etapa_gasto_http(servico, requisicao)
    inicio = time.monotonic()
    try:
        kwargs["allow_redirects"] = False
        resposta = requisicao(*args, **kwargs)
        status = getattr(resposta, "status_code", None)
        if isinstance(status, int) and 300 <= status < 400:
            raise requests.HTTPError(f"Redirecionamento HTTP recusado ({status})", response=resposta)
        _registrar_gasto_http(etapa, servico, kwargs, inicio, resposta=resposta,
                             url=args[0] if args else None)
        return resposta
    except requests.RequestException as erro:
        _registrar_gasto_http(etapa, servico, kwargs, inicio, falha=True,
                             url=args[0] if args else None)
        erro.args = (redigir(str(erro)),)
        raise erro from None
    except Exception:
        _registrar_gasto_http(etapa, servico, kwargs, inicio, falha=True,
                             url=args[0] if args else None)
        raise


def _etapa_gasto_http(servico: str, requisicao: Callable[..., requests.Response]) -> str | None:
    """So POST de servico mapeado vira recibo; GET e M4 ficam fora."""
    if servico not in _ETAPAS_GASTO_HTTP:
        return None
    if getattr(requisicao, "__name__", "") != "post":
        return None
    return _ETAPAS_GASTO_HTTP[servico]


def _host_gemini(url: object) -> bool:
    """Endpoint do Google (inclusive o compatível `/openai`) continua Gemini."""
    if not isinstance(url, str):
        return False
    try:
        return urlsplit(url).hostname == "generativelanguage.googleapis.com"
    except ValueError:
        return False


def _provedor_gasto_http(servico: str, kwargs: dict, url: object = None) -> str:
    """Provedor efetivo da chamada, sem guardar URL nem cabecalho no recibo."""
    if servico == "llm":
        cabecalhos = {
            str(nome).lower(): valor for nome, valor in (kwargs.get("headers") or {}).items()
        }
        if "x-goog-api-key" in cabecalhos:
            return "gemini"
        if "chatgpt-account-id" in cabecalhos:
            return "codex"
        if _host_gemini(url):
            return "gemini"
        return "openai"
    if servico in ("tts_gemini", "qa_estilo"):
        return "gemini"
    if servico == "jev":
        return "typesafe"
    return servico


def _inteiro_gasto(valor: object) -> int | None:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 0:
        return None
    return valor


def _tokens_gasto(origem: dict, prompt: str, completion: str,
                  total_nome: str) -> dict[str, int]:
    """Contadores de token com nomes comuns; ausente/invalido nao vira zero."""
    unidades: dict[str, int] = {}
    entrada = _inteiro_gasto(origem.get(prompt))
    saida = _inteiro_gasto(origem.get(completion))
    if entrada is not None:
        unidades["prompt_tokens"] = entrada
    if saida is not None:
        unidades["completion_tokens"] = saida
    total = _inteiro_gasto(origem.get(total_nome))
    if total is None and unidades:
        total = sum(unidades.values())
    if total is not None:
        unidades["total_tokens"] = total
    return unidades


def _url_imagem_minimax(corpo: object) -> str | None:
    """Primeira URL nos formatos que o parser do MiniMax aceita."""
    if not isinstance(corpo, dict):
        return None
    for caminho in (("images",), ("data", "image_urls"), ("data", "urls")):
        no = corpo
        try:
            for chave in caminho:
                no = no[chave]
        except (KeyError, TypeError):
            continue
        if not isinstance(no, list) or not no:
            continue
        primeiro = no[0]
        url = primeiro.get("url") if isinstance(primeiro, dict) else primeiro
        if isinstance(url, str) and url:
            return url
    return None


def _resposta_minimax_ok(corpo: object) -> bool:
    """HTTP 200 só é sucesso com `base_resp.status_code == 0` e URL de imagem."""
    if not isinstance(corpo, dict):
        return False
    base = corpo.get("base_resp")
    if isinstance(base, dict):
        codigo = base.get("status_code")
        if isinstance(codigo, int) and not isinstance(codigo, bool) and codigo != 0:
            return False
    return _url_imagem_minimax(corpo) is not None


def _tarefa_runware(kwargs: dict) -> str | None:
    """`taskType` do payload Runware (POST manda `[payload]`; GET nao tem)."""
    corpo = kwargs.get("json")
    if isinstance(corpo, list):
        corpo = corpo[0] if corpo else None
    if isinstance(corpo, dict):
        tarefa = corpo.get("taskType")
        return tarefa if isinstance(tarefa, str) else None
    return None


def _unidades_gasto_http(servico: str, corpo: object,
                         kwargs: dict | None = None) -> dict[str, int]:
    """Unidades conhecidas da resposta; desconhecidas ficam de fora."""
    if servico == "minimax" and _resposta_minimax_ok(corpo):
        return {"imagens": 1}
    if servico == "runware" and isinstance(corpo, dict):
        dados = corpo.get("data")
        if isinstance(dados, list) and dados:
            if kwargs is not None and _tarefa_runware(kwargs) == "removeBackground":
                return {"remocao_fundo": 1}
            return {"imagens": 1}
    if not isinstance(corpo, dict):
        return {}
    if servico == "llm" and isinstance(corpo.get("usage"), dict):
        return _tokens_gasto(corpo["usage"], "prompt_tokens", "completion_tokens",
                             "total_tokens")
    if servico in ("llm", "tts_gemini", "qa_estilo") and isinstance(
        corpo.get("usageMetadata"), dict
    ):
        return _tokens_gasto(corpo["usageMetadata"], "promptTokenCount",
                             "candidatesTokenCount", "totalTokenCount")
    return {}


def _custo_gasto_http(servico: str, corpo: object) -> float | None:
    """Custo real so quando o Runware devolve `data[0]["cost"]` numerico valido."""
    if servico != "runware" or not isinstance(corpo, dict):
        return None
    dados = corpo.get("data")
    if not isinstance(dados, list) or not dados or not isinstance(dados[0], dict):
        return None
    valor = dados[0].get("cost")
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    numero = float(valor)
    if not math.isfinite(numero) or numero < 0:
        return None
    return numero


def _registrar_gasto_http(
    etapa: str | None,
    servico: str,
    kwargs: dict,
    inicio: float,
    *,
    resposta: requests.Response | None = None,
    falha: bool = False,
    url: object = None,
) -> None:
    """Um recibo por tentativa; medir nunca derruba a requisicao."""
    try:
        from . import gastos

        if etapa is None or gastos.contexto_atual() is None:
            return
        corpo: object = None
        status = "falha" if falha else "ok"
        if resposta is not None and not falha:
            codigo = getattr(resposta, "status_code", None)
            if isinstance(codigo, int) and codigo >= 400:
                status = "falha"
            elif not kwargs.get("stream"):
                try:
                    corpo = resposta.json()
                except (ValueError, TypeError, AttributeError):
                    corpo = None
                if servico == "minimax" and not _resposta_minimax_ok(corpo):
                    status = "falha"
        unidades = _unidades_gasto_http(servico, corpo, kwargs) if status == "ok" else {}
        custo = _custo_gasto_http(servico, corpo) if status == "ok" else None
        gastos.registrar(
            etapa,
            _provedor_gasto_http(servico, kwargs, url),
            recibo_id=gastos.novo_id(),
            duracao_s=time.monotonic() - inicio,
            unidades=unidades or None,
            custo_real_usd=custo,
            status=status,
            motivo="erro_api" if status == "falha" else None,
        )
    except Exception:  # noqa: BLE001 - registro nao pode quebrar a chamada HTTP
        pass


def iterar_http(resposta: requests.Response, tamanho: int = 65536) -> Iterator[bytes]:
    """Oculta credenciais nas falhas de leitura adiada do corpo HTTP."""
    try:
        yield from resposta.iter_content(tamanho)
    except requests.RequestException as erro:
        erro.args = (redigir(str(erro)),)
        raise erro from None


def verificar_http(resposta: requests.Response) -> None:
    """Mantem HTTPError, mas impede que a URL exponha credenciais na mensagem."""
    try:
        resposta.raise_for_status()
    except requests.HTTPError as erro:
        erro.args = (redigir(str(erro)),)
        raise erro from None


def slugify(texto: str, limite: int = 50) -> str:
    base = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-zA-Z0-9]+", "-", base.lower()).strip("-")
    return (base or "short")[:limite].strip("-") or "short"


def ler_temas(caminho: str) -> list[str]:
    temas: list[str] = []
    with open(caminho, encoding="utf-8") as f:
        for linha in f:
            linha = linha.strip()
            if linha and not linha.startswith("#"):
                temas.append(linha)
    return temas


def carregar_dotenv(caminho: str | None = None) -> str | None:
    """Carrega .env (raiz do projeto ou cwd) sem sobrescrever o ambiente real."""
    import os

    if os.environ.get("DRAMAMUSE_NO_DOTENV") == "1":
        return None
    raiz_projeto = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    candidatos = [caminho] if caminho else []
    candidatos += [os.path.join(os.getcwd(), ".env"), os.path.join(raiz_projeto, ".env")]
    for cand in candidatos:
        if cand and os.path.isfile(cand):
            with open(cand, encoding="utf-8") as f:
                for linha in f:
                    linha = linha.strip()
                    if not linha or linha.startswith("#") or "=" not in linha:
                        continue
                    k, v = linha.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip("'\""))
            return cand
    return None


def sem_bearer(valor: str) -> str:
    valor = (valor or "").strip().strip("'\"")
    return valor[len("Bearer "):] if valor.startswith("Bearer ") else valor


class AudioInvalido(ValueError):
    """O arquivo é comprovadamente áudio inválido no formato contratado.

    Cobre sem amostras decodificadas, silêncio digital, taxa/canais errados e
    arquivo que o ffprobe/ffmpeg não consegue ler. Falha operacional do
    validador (binário ausente, timeout ou erro de execução) não vira este
    tipo: propaga como erro da etapa, que decide o retry sem descartar mídia
    já paga."""


def validar_audio(caminho: str, formato: str, *,
                  sample_rate: int | None = None,
                  channels: int | None = None,
                  permitir_silencio: bool = False) -> float:
    """Valida o formato contratado e decodifica todo o audio antes da promocao.

    Áudio inválido levanta `AudioInvalido` (um `ValueError`); `TimeoutExpired`,
    `FileNotFoundError` do binário e demais falhas de execução propagam como
    estão, para o chamador retentar sem apagar o que já foi pago."""
    import json
    import math
    import subprocess

    try:
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "format=duration,format_name:stream=codec_type,sample_rate,channels",
             "-of", "json", caminho],
            capture_output=True, text=True, check=True, timeout=30)
        dados = json.loads(probe.stdout)
        duracao = float(dados["format"]["duration"])
        streams = dados.get("streams", [])
        if (formato not in dados["format"]["format_name"].split(",")
                or not streams or any(s.get("codec_type") != "audio" for s in streams)
                or not math.isfinite(duracao) or duracao <= 0):
            raise ValueError("Audio invalido")
        if sample_rate is not None and any(int(s["sample_rate"]) != sample_rate for s in streams):
            raise ValueError("Taxa de amostragem invalida")
        if channels is not None and any(int(s["channels"]) != channels for s in streams):
            raise ValueError("Numero de canais invalido")
        cmd = ["ffmpeg", "-nostdin", "-v", "error" if permitir_silencio else "info",
               "-xerror", "-i", caminho, "-map", "0:a"]
        if not permitir_silencio:
            cmd += ["-af", "volumedetect"]
        cmd += ["-progress", "pipe:1", "-f", "null", "-"]
        decode = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=120)
        tempos = [int(linha.split("=", 1)[1]) for linha in decode.stdout.splitlines()
                  if linha.startswith("out_time_us=")]
        if not tempos or max(tempos) <= 0:
            raise ValueError("Audio sem amostras decodificadas")
        if not permitir_silencio:
            # Silencio digital (PCM zerado) nao tem pico: o volumedetect imprime
            # `-inf` (o regex nao casa) ou um valor muito baixo. Fala de verdade
            # atenuada, mesmo a -62 dBFS, tem sinal e nao pode ser recusada: so
            # avisa. O corte em -90 dB separa ruido de quantizacao de silencio.
            m_vol = re.search(r"max_volume:\s*([-+]?\d+(?:\.\d+)?)\s*dB", decode.stderr)
            if not m_vol or float(m_vol.group(1)) <= -90.0:
                raise ValueError("Audio silencioso")
            nivel = float(m_vol.group(1))
            if nivel <= -60.0:
                print(f"Aviso: audio com pico baixo ({nivel:.1f} dBFS) "
                      "aceito como fala atenuada", flush=True)
        return duracao
    except subprocess.CalledProcessError as erro:
        # Processo morto por sinal (SIGKILL/SIGSEGV dão returncode < 0) não diz
        # nada sobre o conteúdo: é falha operacional e propaga como está, para
        # não descartar mídia paga. Só a recusa do próprio ffprobe/ffmpeg
        # (código > 0) prova que o arquivo é inválido.
        if erro.returncode is not None and erro.returncode < 0:
            raise
        # TimeoutExpired não é CalledProcessError e propaga como falha
        # operacional (assim como FileNotFoundError/OSError de execução).
        raise AudioInvalido("Arquivo sem audio valido no formato " + formato) from erro
    except (ValueError, KeyError, TypeError) as erro:
        raise AudioInvalido("Arquivo sem audio valido no formato " + formato) from erro


def linha_concat(caminho: str | os.PathLike) -> str:
    """O demuxer concat do FFmpeg só interpreta escapes fora das aspas."""
    absoluto = os.path.abspath(caminho)
    if "\n" in absoluto or "\r" in absoluto:
        raise ValueError("caminho de mídia com quebra de linha")
    return "file '" + absoluto.replace("'", "'\\''") + "'\n"
