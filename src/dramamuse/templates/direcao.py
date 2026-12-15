"""Direção de arte para as falas aprovadas de Ficha e Atlas."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .. import artifacts, llm, recuperacao
from .animado import _extrair_json


def _partes(template, cenas):
    falas = [c["fala"].strip() for c in cenas]
    if not 6 <= len(falas) <= 8:
        raise ValueError("Ficha e Atlas exigem de seis a oito cenas aprovadas")
    if template == "ficha":
        return ["abertura", "ficha", "sinais", "regra", "pergunta"], [
            falas[0], " ".join(falas[1:-3]), *falas[-3:]]
    if template != "atlas":
        raise ValueError(f"composição desconhecida: {template}")
    if len(falas) == 6:
        # Uma cena de lenda pode conter dois acontecimentos narrados.
        opcoes = [(i, re.split(r"(?<=[.!?])\s+", falas[i])) for i in (2, 3)]
        i, frases = max(opcoes, key=lambda item: len(item[1]))
        if len(frases) < 2:
            raise ValueError("Atlas exige três cenas de lenda ou uma pausa entre frases")
        meio = len(frases) // 2
        falas[i:i+1] = [" ".join(frases[:meio]), " ".join(frases[meio:])]
    return ["abertura", "sinal", *(["lenda"] * (len(falas)-4)), "ordem", "fecho"], falas


def _limitar_literal(texto: str, limite: int = 65) -> str:
    """Corta no espaço anterior ao limite para preservar palavras inteiras."""
    texto = texto.strip()
    if len(texto) <= limite:
        return texto
    corte = texto.rfind(" ", 0, limite + 1)
    if corte <= 0:
        raise ValueError(f"trecho literal excede {limite} caracteres sem corte de palavra")
    return texto[:corte].rstrip()


def _frase_de_fundo(fala: str) -> str:
    frase = re.split(r"(?<=[.!?])\s+", fala.strip())[0].strip() or fala.strip()
    return frase[:160].strip()


def _fundos_previa(falas: list[str]) -> tuple[list[str], list[int]]:
    """Três ou quatro cenários distintos derivados das falas, um índice por fala."""
    fundos: list[str] = []
    for fala in falas:
        sujeito = _frase_de_fundo(fala)
        if sujeito.casefold() not in {item.casefold() for item in fundos}:
            fundos.append(sujeito)
        if len(fundos) == 4:
            break
    for indice in range(len(fundos)):
        while len(fundos) < 3:
            fundos.append(f"{fundos[indice]} (scene {len(fundos) + 1})")
    mapa = [min(i, len(fundos) - 1) for i in range(len(falas))]
    return fundos, mapa


def _previa(template, roteiro, falas):
    if template == "ficha":
        nome = roteiro.get("criatura")
        if isinstance(nome, dict):
            nome = nome.get("nome")
        fundos, mapa = _fundos_previa(falas)
        return {"criatura": {"nome": nome or roteiro["titulo"],
                             "origem": roteiro.get("local") or "Folklore", "ameaca": 4,
                             "linhas": [f.split(".")[0][:48] for f in falas[1:3]],
                             "sujeito_imagem": roteiro["titulo"]},
                "regra": _limitar_literal(falas[-2].split(".")[0]),
                "pergunta": _limitar_literal(falas[-1].split(".")[-1].strip()),
                "fundo_sujeito": fundos[0],
                "fundos": fundos, "fundo_por_fala": mapa}
    alerta = re.search(r"\b[A-Z]{2,}(?: [A-Z]+)+", falas[0])
    return {"pais": roteiro.get("pais") or falas[0].split(",")[0].removeprefix("In "),
            "sinal": roteiro.get("sinal") or falas[0].partition(",")[2].partition(",")[0].strip(),
            "ordem": roteiro.get("ordem") or (alerta.group() if alerta else ""),
            "bandeira": {"faixas": ["#163821", "#f7cc30"], "orientacao": "h"},
            "silhuetas": [{"id": "criatura", "sujeito": roteiro["titulo"]}],
            "quadros": [["criatura"] for _ in falas]}


def _compor(template, roteiro, arte, tipos, falas):
    cenas = [{"tipo": tipo, "fala": fala} for tipo, fala in zip(tipos, falas, strict=True)]
    if template == "atlas":
        quadros = arte["quadros"]
        if not isinstance(quadros, list) or len(quadros) != len(cenas):
            raise ValueError("Atlas exige um quadro para cada fala")
        for cena, ids in zip(cenas, quadros, strict=True):
            if not isinstance(ids, list) or not 1 <= len(ids) <= 2 or len(set(ids)) != len(ids):
                raise ValueError("cada quadro precisa de uma ou duas silhuetas distintas")
            cena["silhuetas"] = ids
        if arte["ordem"] not in falas[-2]:
            raise ValueError("a penúltima cena precisa repetir a ordem literalmente")
    else:
        for campo, fala in (("regra", falas[-2]), ("pergunta", falas[-1])):
            if len(arte[campo]) > 65 or arte[campo] not in fala:
                raise ValueError(f"{campo} precisa ser um trecho literal de até 65 caracteres")
        if "fundos" in arte or "fundo_por_fala" in arte:
            fundos = arte.get("fundos")
            mapa = arte.get("fundo_por_fala")
            if (not isinstance(fundos, list) or not 3 <= len(fundos) <= 4
                    or not all(isinstance(f, str) and f.strip() for f in fundos)):
                raise ValueError("ficha exige 3 ou 4 fundos distintos")
            fundos = [f.strip() for f in fundos]
            if len({f.casefold() for f in fundos}) != len(fundos):
                raise ValueError("os fundos da ficha precisam ser distintos")
            if (not isinstance(mapa, list) or len(mapa) != len(cenas)
                    or any(not isinstance(i, int) or isinstance(i, bool)
                           or not 0 <= i < len(fundos) for i in mapa)):
                raise ValueError("fundo_por_fala precisa de um índice válido por fala")
            if set(mapa) != set(range(len(fundos))):
                raise ValueError("cada fundo precisa dirigir pelo menos uma fala")
            for cena, indice in zip(cenas, mapa, strict=True):
                cena["fundo"] = indice
            arte = {k: v for k, v in arte.items() if k != "fundo_por_fala"}
            arte = {**arte, "fundos": fundos, "fundo_sujeito": fundos[0]}
        else:
            if not isinstance(arte.get("fundo_sujeito"), str) or not arte["fundo_sujeito"].strip():
                raise ValueError("fundo_sujeito precisa ser texto não vazio")
    return {**arte, "titulo": roteiro["titulo"], "falas": cenas}


def montar(template: str, roteiro: dict, pasta_cache: Path, dry_run: bool) -> dict:
    from .ilustrado import PILOTOS
    piloto = PILOTOS[template]
    tipos, falas = _partes(template, roteiro["cenas"])
    dados = {"titulo": roteiro["titulo"], "falas": falas, "tipos": tipos,
             "template": template, "dry_run": dry_run}
    chave = recuperacao.impressao(dados)
    destino = pasta_cache / "direcao.json"
    if destino.exists():
        salvo = json.loads(destino.read_text(encoding="utf-8"))
        if salvo.get("chave") == chave:
            plano = _compor(template, roteiro, salvo["arte"], tipos, falas)
            piloto.validar_roteiro(plano)
            return plano
    esquema = (
        'Return criatura {nome, origem, ameaca (integer 1-5), linhas (three signs, '
        'each under 36 characters), sujeito_imagem (isolated creature description)}, '
        'regra and pergunta. Quote the survival rule and final question from the '
        'script. Keep both within 65 characters. Also return fundos: an array of '
        '3 or 4 distinct illustrated empty backgrounds (no creature, no people, '
        'no text) that follow the story beats, and fundo_por_fala: one zero-based index into '
        'fundos for each speech in order, using every fundo at least once.'
        if template == "ficha" else
        'Return pais, sinal and ordem as exact excerpts of the opening. Ordem must '
        'be uppercase and repeated in the penultimate speech. Include bandeira '
        '{faixas: two or three #RRGGBB strings in flag order, orientacao: h or v}, '
        'silhuetas: 3-5 objects {id: lowercase ascii word, sujeito: isolated visual '
        'subject, precise anatomy including the correct limb count, no ground or shadow}, quadros: one array of 1-2 distinct silhouette ids per speech, '
        'in order, showing the action in that speech.')
    mensagens = [{"role": "system", "content": "Art direct an English folklore short. "
                  "Only output JSON. Never rewrite narration. " + esquema},
                 {"role": "user", "content": json.dumps(dados, ensure_ascii=False)}]
    for tentativa in range(2):
        resposta = None
        try:
            if dry_run:
                arte = _previa(template, roteiro, falas)
            else:
                resposta = llm.completar(mensagens)
                arte = _extrair_json(resposta)
                if template == "ficha" and "fundos" not in arte:
                    raise ValueError("ficha exige 3 ou 4 fundos e fundo_por_fala")
            plano = _compor(template, roteiro, arte, tipos, falas)
            piloto.validar_roteiro(plano)
        except (KeyError, TypeError, ValueError, IndexError) as erro:
            if dry_run or tentativa:
                raise ValueError(f"direção de {template} inválida: {erro}") from erro
            if resposta is not None:
                mensagens.append({"role": "assistant", "content": resposta})
            mensagens.append({"role": "user", "content": f"Correct the full JSON. Error: {erro}"})
        else:
            artifacts.atomic_json(destino, {"chave": chave, "arte": arte})
            return plano
    raise ValueError(f"direção de {template} inválida: tentativas esgotadas")
