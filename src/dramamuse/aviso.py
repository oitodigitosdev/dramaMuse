"""Aviso externo do job: o `avisar.sh` do rotinas-vps, sem derrubar o job.

Falha de gate, `--verificar` reprovado e erro critico do job das 20:30 precisam
chegar no canal `dramamuse-avisos` mesmo quando o proprio episodio falhou. O
transporte ja existe (`/root/hermes-work/rotinas-vps/avisar.sh`: Slack com queda
para o Telegram); aqui so montamos o texto, chamamos o script e nunca deixamos a
entrega mudar o resultado do job.

Sem rede propria e sem segredo em argv: o script le o token do arquivo dele. O
texto passa por `utils.redigir` antes de sair.

`DRAMAMUSE_AVISO=0` desliga; `DRAMAMUSE_AVISAR` aponta outro script (teste) e
`DRAMAMUSE_AVISO_CANAL` outro canal.
"""
from __future__ import annotations

import os
import subprocess

from .utils import redigir

VARIAVEL = "DRAMAMUSE_AVISO"
VARIAVEL_SCRIPT = "DRAMAMUSE_AVISAR"
VARIAVEL_CANAL = "DRAMAMUSE_AVISO_CANAL"
SCRIPT_PADRAO = "/root/hermes-work/rotinas-vps/avisar.sh"
CANAL_PADRAO = "dramamuse-avisos"
TIMEOUT_S = 60
DESLIGADOS = ("0", "false", "nao", "no", "off")


def ligado() -> bool:
    """`DRAMAMUSE_AVISO=1` (padrao) liga; 0/false/nao/off desliga."""
    return os.environ.get(VARIAVEL, "1").strip().lower() not in DESLIGADOS


def enviar(mensagem: str, *, canal: str | None = None, script: str | None = None,
           timeout: float = TIMEOUT_S) -> bool:
    """Manda `mensagem` pelo avisar.sh. Devolve se entregou; nunca levanta."""
    texto = redigir(str(mensagem or "")).strip()
    if not texto or not ligado():
        return False
    caminho = script or os.environ.get(VARIAVEL_SCRIPT, "").strip() or SCRIPT_PADRAO
    if not os.access(caminho, os.X_OK):
        return False
    destino = canal or os.environ.get(VARIAVEL_CANAL, "").strip() or CANAL_PADRAO
    try:
        resultado = subprocess.run([caminho, destino], input=texto + "\n", text=True,
                                   capture_output=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return resultado.returncode == 0
