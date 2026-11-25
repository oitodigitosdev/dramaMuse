"""Alerta de falha dura da fabrica de roteiro: JSON local por padrao; Slack so por env.

`registrar` SEMPRE grava `{diretorio}/alertas/slack-{id}.json` com a mencao
literal `<@Marcos>`, `enviado: false` em dry-run e a mensagem passada por
`utils.redigir`. Em dry-run o modulo nao importa urllib, requests nem socket: o
teste monkeypatcha `socket.socket` e prova que nao foi chamado.

`enviar` e o unico caminho de rede e NAO roda por padrao: `registrar` so chama
`enviar` quando `dry_run=False` E `permitir_envio=True` E a env
`DRAMAMUSE_SLACK_WEBHOOK` existe. O default e `permitir_envio=False`, para uma
falha de gate nunca disparar mensagem externa por acidente. A URL do webhook nao
mora no codigo e o id real do Slack nao foi confirmado (a mencao e o literal
`<@Marcos>`).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from .utils import redigir

MENCAO = "@Marcos"
MENCAO_STR = "<@Marcos>"
VARIAVEL_WEBHOOK = "DRAMAMUSE_SLACK_WEBHOOK"


def _agora() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def registrar(episodio_id: str, mensagem: str, dry_run: bool = True,
              diretorio: str = ".", mencao: str = MENCAO,
              permitir_envio: bool = False) -> str:
    """Grava o alerta e devolve o caminho. So envia com `permitir_envio=True`.

    Default `permitir_envio=False`: nem com `dry_run=False` e a env do webhook
    setada a mensagem sai. Dry-run nunca abre socket e grava `enviado: false`.
    """
    pasta = os.path.join(diretorio, "alertas")
    os.makedirs(pasta, exist_ok=True)
    destino = os.path.join(pasta, f"slack-{episodio_id}.json")
    texto = redigir(f"<@{mencao.lstrip('@')}> falha dura na fabrica de roteiro: {mensagem}")
    dado = {
        "id": str(episodio_id),
        "mencao": mencao,
        "texto": texto,
        "enviado": False,
        "dry_run": bool(dry_run),
        "criado_em": _agora(),
    }
    if not dry_run and permitir_envio:
        url = os.environ.get(VARIAVEL_WEBHOOK)
        if url:
            dado["enviado"] = enviar(texto, url)
        else:
            dado["motivo_sem_envio"] = f"{VARIAVEL_WEBHOOK} ausente"
    elif not dry_run:
        dado["motivo_sem_envio"] = "permitir_envio=False"
    tmp = destino + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dado, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, destino)
    return destino


def enviar(texto: str, url: str | None = None) -> bool:
    """POST do texto no webhook do Slack. Separado de proposito: so com dry_run=False.

    Nao chamado nesta versao (fabrica de roteiro em rede nao liberada); a URL vem
    da env `DRAMAMUSE_SLACK_WEBHOOK`, nunca do codigo.
    """
    import urllib.request

    destino = url or os.environ.get(VARIAVEL_WEBHOOK)
    if not destino:
        raise RuntimeError(f"{VARIAVEL_WEBHOOK} ausente: nada a enviar")
    corpo = json.dumps({"text": redigir(str(texto))}).encode("utf-8")
    pedido = urllib.request.Request(
        destino, data=corpo, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(pedido, timeout=10) as resposta:  # noqa: S310
        return 200 <= int(resposta.status) < 300
