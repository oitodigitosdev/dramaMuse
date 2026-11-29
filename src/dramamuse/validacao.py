"""Lista anti-clichê (slop) usada nos prompts de roteiro.

O módulo é folha: não importa os módulos do pipeline, para poder ser usado por
eles sem ciclo.
"""
from __future__ import annotations

# Clichês de IA que o modelo deixa passar: EN e PT, na forma mais comum.
FRASES_PROIBIDAS_SLOP: tuple[str, ...] = (
    "little did he know",
    "little did she know",
    "little did they know",
    "little did i know",
    "chills down my spine",
    "shivers down my spine",
    "sent chills down",
    "blood ran cold",
    "testament to",
    "delve into",
    "in a world where",
    "more than meets the eye",
    "what happened next will shock",
    "you won't believe what",
    "not for the faint of heart",
    "mal sabia ele",
    "mal sabia ela",
    "um arrepio na espinha",
    "gelou o sangue",
)
