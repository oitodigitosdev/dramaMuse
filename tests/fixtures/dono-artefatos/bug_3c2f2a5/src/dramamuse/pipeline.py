# 3c2f2a5^ (OIT-37): o pipeline regravou uma copia velha de manifesto.json e
# apagou cartela_final_s. Trecho minimo do bug; o lint tem que nomear
# manifesto._gravar.
import json
import os


def _gerar_episodio(pasta: str, manifesto: dict, resumo_visual: dict) -> dict:
    if resumo_visual:
        manifesto["juiz_visual"] = resumo_visual
        with open(os.path.join(pasta, "manifesto.json"), "w", encoding="utf-8") as f:
            json.dump(manifesto, f, ensure_ascii=False, indent=2)
    return {"pasta": pasta}
