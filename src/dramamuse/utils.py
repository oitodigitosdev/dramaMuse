"""Utilidades pequenas e testaveis."""
import os
import re
import unicodedata
from collections.abc import Callable, Iterator
from urllib.parse import quote, quote_plus

import requests


_SECRETO_NO_NOME = re.compile(r"_API_KEY(?:_\d+)?$|_(?:TOKEN|SECRET)$")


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
    """Oculta credenciais nas falhas anteriores a uma resposta HTTP."""
    from .custo import reservar
    reservar(kwargs.pop("_servico", "http"))
    try:
        kwargs["allow_redirects"] = False
        resposta = requisicao(*args, **kwargs)
        status = getattr(resposta, "status_code", None)
        if isinstance(status, int) and 300 <= status < 400:
            raise requests.HTTPError(f"Redirecionamento HTTP recusado ({status})", response=resposta)
        return resposta
    except requests.RequestException as erro:
        erro.args = (redigir(str(erro)),)
        raise erro from None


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
