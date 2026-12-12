"""Inspecao de caminhos sem seguir symlinks.

Modulo neutro (so biblioteca padrao) para checagens de seguranca usadas por
`limpeza` e `referencias` sem que um arraste dependencias pesadas do outro.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path


def componentes_sem_symlink(caminho: Path) -> bool:
    """True se nenhum componente do caminho, inclusive a raiz, e symlink.

    Componente inexistente ou erro de inspecao devolve False (nao opera).
    Caminho vazio (`Path(".")`) e o diretorio atual: aceita.
    """
    caminho = Path(caminho)
    partes = caminho.parts
    if not partes:
        return True
    atual = Path(partes[0]) if caminho.is_absolute() else Path()
    for parte in (partes[1:] if caminho.is_absolute() else partes):
        atual = atual / parte
        try:
            info = os.lstat(atual)
        except OSError:
            return False
        if stat.S_ISLNK(info.st_mode):
            return False
    return True
