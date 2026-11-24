# a8fd7e2^: _registrar_jev regravou post.md e apagou os creditos CC-BY da
# trilha. Trecho minimo do bug; o lint tem que nomear pipeline.escrever_post.
import json
import os


def _registrar_jev(pasta: str, roteiro: dict, nota, motivo: str, tentativa: int,
                   aprovado: bool) -> None:
    os.makedirs(pasta, exist_ok=True)
    with open(os.path.join(pasta, "roteiro.json"), "w", encoding="utf-8") as f:
        json.dump(roteiro, f, ensure_ascii=False, indent=2)
    status = "aprovado" if aprovado else "reprovado"
    with open(os.path.join(pasta, "post.md"), "w", encoding="utf-8") as f:
        f.write(f"Jev: {nota} — {motivo}\nStatus: {status}\nTentativa: {tentativa}\n")
