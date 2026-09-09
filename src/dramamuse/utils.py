"""Utilidades pequenas e testaveis."""
import re
import unicodedata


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
