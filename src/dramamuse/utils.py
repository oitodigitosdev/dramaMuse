"""Utilidades pequenas e testaveis."""
import os
import re
import unicodedata
from collections.abc import Callable, Iterator
from urllib.parse import quote, quote_plus

import requests


def redigir(texto: str) -> str:
    """Oculta credenciais do ambiente e formatos conhecidos em mensagens de erro."""
    valores = set()
    for nome, valor in os.environ.items():
        if nome.endswith(("_API_KEY", "_TOKEN", "_SECRET")) or nome.startswith(("BUFFER_", "CLOUDINARY_")):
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
        return requisicao(*args, **kwargs)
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
