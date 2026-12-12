import json
from types import SimpleNamespace

import pytest

from dramamuse import remotion_m4


# --- revisao visual: JSON de edits estrito, sem rede/node/render -------------

_TSX_REVISAO = (
    "import React from 'react';\n"
    "export const Episode: React.FC = () => null;\n"
    "const MARCA_A = 'ALVO_A';\n"
    "const MARCA_B = 'ALVO_B';\n"
    "const MARCA_C = 'ALVO_C';\n"
    + "// preenchimento para o piso de 200 bytes\n" * 10
)


def _rodar_revisao(
    tmp_path, monkeypatch, resposta, *,
    finish="stop", tsc=0, tsc_erro=False, conteudo=_TSX_REVISAO,
):
    work = tmp_path / "work"
    work.mkdir()
    pasta = tmp_path / "ep"
    pasta.mkdir()
    episode_tsx = work / "Episode.tsx"
    episode_tsx.write_bytes(conteudo.encode("utf-8"))
    monkeypatch.setattr(
        remotion_m4, "_renderizar_stills", lambda *a, **k: [work / "frame.png"] * 4,
    )
    monkeypatch.setattr(remotion_m4, "_codificar_still_revisao", lambda *a, **k: "x")
    monkeypatch.setattr(remotion_m4, "_chamar_m4_api", lambda *a, **k: (
        resposta, {"finish_reason": finish, "estimated_cost_usd": 0.0},
    ))

    def fake_tsc(_work):
        if tsc_erro:
            raise RuntimeError("tsc explodiu")
        return SimpleNamespace(returncode=tsc, stdout="", stderr="")

    monkeypatch.setattr(remotion_m4, "_rodar_tsc", fake_tsc)
    uso = remotion_m4._revisar_visual(work, episode_tsx, "chave", 360, pasta)
    return uso, episode_tsx.read_text(encoding="utf-8")


def _json_edits(edits):
    return "```json\n" + json.dumps({"edits": edits}) + "\n```"


def test_json_edits_menor_que_tsx_completo_legado():
    json_edits = _json_edits([{"before": "ALVO_A", "after": "ALVO_NOVO"}])
    legado = "```tsx\n" + _TSX_REVISAO.replace("ALVO_A", "ALVO_NOVO") + "\n```"
    assert len(json_edits.encode("utf-8")) < len(legado.encode("utf-8"))


def test_prompt_revisao_prefere_json_de_edits_e_embute_tsx():
    prompt = remotion_m4._prompt_revisao(_TSX_REVISAO)
    assert '"edits"' in prompt
    assert "```json" in prompt
    assert "simultaneously" in prompt
    assert _TSX_REVISAO in prompt
    assert "legacy" not in prompt


def test_edits_do_texto_aceita_json_cercado():
    edits = remotion_m4._edits_do_texto(_json_edits([
        {"before": "ALVO_A", "after": "ALVO_Z"},
    ]))
    assert edits == [("ALVO_A", "ALVO_Z")]


def test_edits_do_texto_sem_json_devolve_none():
    assert remotion_m4._edits_do_texto("OK. Looks clean.") is None
    assert remotion_m4._edits_do_texto("```tsx\nexport const Episode = 1;\n```") is None


def test_edits_do_texto_rejeita_chave_duplicada():
    bruto = '{"edits":[{"before":"ALVO_A","before":"ALVO_B","after":"x"}]}'
    with pytest.raises(remotion_m4._ErroEdits):
        remotion_m4._edits_do_texto(bruto)


def test_edits_do_texto_rejeita_tipos_errados():
    with pytest.raises(remotion_m4._ErroEdits):
        remotion_m4._edits_do_texto(json.dumps({"edits": "x"}))
    with pytest.raises(remotion_m4._ErroEdits):
        remotion_m4._edits_do_texto(json.dumps({"edits": [{"before": 1, "after": "x"}]}))
    with pytest.raises(remotion_m4._ErroEdits):
        remotion_m4._edits_do_texto(json.dumps({"edits": [], "extra": 1}))


def test_edits_do_texto_rejeita_quantidade_e_tamanho():
    muitos = [{"before": f"ALVO_{i}", "after": "x"} for i in range(remotion_m4._MAX_EDITS + 1)]
    with pytest.raises(remotion_m4._ErroEdits):
        remotion_m4._edits_do_texto(json.dumps({"edits": muitos}))
    grande = "x" * (remotion_m4._MAX_BYTES_CAMPO_EDIT + 1)
    with pytest.raises(remotion_m4._ErroEdits):
        remotion_m4._edits_do_texto(json.dumps({"edits": [
            {"before": "ALVO_A", "after": grande},
        ]}))
    enorme = "y" * (remotion_m4._MAX_BYTES_JSON_EDITS + 1)
    with pytest.raises(remotion_m4._ErroEdits):
        remotion_m4._edits_do_texto(enorme + '"edits"')


def test_edits_do_texto_rejeita_lixo():
    with pytest.raises(remotion_m4._ErroEdits):
        remotion_m4._edits_do_texto(
            "Segue o ajuste:\n" + _json_edits([{"before": "ALVO_A", "after": "x"}]),
        )


def test_edits_do_texto_rejeita_array_envolvendo_objeto():
    bruto = json.dumps([{"edits": [{"before": "ALVO_A", "after": "x"}]}])
    with pytest.raises(remotion_m4._ErroEdits):
        remotion_m4._edits_do_texto(bruto)


def test_edits_do_texto_rejeita_cerca_sem_fim():
    bruto = '```json\n{"edits":[{"before":"ALVO_A","after":"x"}]}'
    with pytest.raises(remotion_m4._ErroEdits):
        remotion_m4._edits_do_texto(bruto)


def test_edits_do_texto_rejeita_before_branco_ausente_e_ambiguo():
    with pytest.raises(remotion_m4._ErroEdits):
        remotion_m4._edits_do_texto(json.dumps({"edits": [
            {"before": "   ", "after": "x"},
        ]}))
    with pytest.raises(remotion_m4._ErroEdits):
        remotion_m4._aplicar_edits_simultaneos("abc", [("ALVO_X", "x")])
    # Duas ocorrencias sobrepostas de "aba" em "ababa" nao contam como alvo unico.
    with pytest.raises(remotion_m4._ErroEdits):
        remotion_m4._aplicar_edits_simultaneos("ababa", [("aba", "x")])
    with pytest.raises(remotion_m4._ErroEdits):
        remotion_m4._aplicar_edits_simultaneos("aaaa", [("aa", "x")])


def test_aplicar_edits_rejeita_intervalos_sobrepostos():
    with pytest.raises(remotion_m4._ErroEdits):
        remotion_m4._aplicar_edits_simultaneos(
            "abcde", [("abc", "1"), ("bcd", "2")],
        )


def test_aplicar_edits_e_simultaneo_contra_o_original():
    original = "A ALVO_A B ALVO_B C"
    novo = remotion_m4._aplicar_edits_simultaneos(
        original, [("ALVO_A", "ALVO_B"), ("ALVO_B", "ALVO_C")],
    )
    assert novo == "A ALVO_B B ALVO_C C"


def test_revisar_visual_aplica_edits_quando_tsc_passa(tmp_path, monkeypatch):
    uso, texto = _rodar_revisao(
        tmp_path, monkeypatch,
        _json_edits([{"before": "ALVO_A", "after": "ALVO_NOVO"}]),
    )
    assert uso["aplicou_correcao"] is True
    assert "ALVO_NOVO" in texto
    assert "ALVO_A" not in texto
    assert "revisao_rejeitada" not in uso


def test_revisar_visual_desanula_edits_quando_tsc_falha_ou_explode(tmp_path, monkeypatch):
    for indice, (tsc, tsc_erro) in enumerate([(1, False), (0, True)]):
        caso = tmp_path / str(indice)
        caso.mkdir()
        uso, texto = _rodar_revisao(
            caso, monkeypatch,
            _json_edits([{"before": "ALVO_A", "after": "ALVO_NOVO"}]),
            tsc=tsc, tsc_erro=tsc_erro,
        )
        assert uso["aplicou_correcao"] is False
        assert texto == _TSX_REVISAO


def test_revisar_visual_preserva_ok(tmp_path, monkeypatch):
    uso, texto = _rodar_revisao(tmp_path, monkeypatch, "OK. Looks clean.")
    assert uso["aplicou_correcao"] is False
    assert "revisao_rejeitada" not in uso
    assert texto == _TSX_REVISAO


def test_revisar_visual_rejeita_truncamento_mesmo_com_tsx_legado_ou_ok(tmp_path, monkeypatch):
    legacy = "```tsx\n" + _TSX_REVISAO.replace("ALVO_A", "ALVO_Z") + "\n```"
    for indice, resposta in enumerate([legacy, "OK. Looks clean."]):
        caso = tmp_path / str(indice)
        caso.mkdir()
        uso, texto = _rodar_revisao(
            caso, monkeypatch, resposta, finish="length",
        )
        assert uso["aplicou_correcao"] is False
        assert uso["revisao_rejeitada"] == "finish_reason_length"
        assert texto == _TSX_REVISAO


def test_revisar_visual_rejeita_json_valido_com_finish_length(tmp_path, monkeypatch):
    uso, texto = _rodar_revisao(
        tmp_path, monkeypatch,
        _json_edits([{"before": "ALVO_A", "after": "ALVO_Z"}]),
        finish="length",
    )
    assert uso["aplicou_correcao"] is False
    assert uso["revisao_rejeitada"] == "finish_reason_length"
    assert texto == _TSX_REVISAO


def test_revisar_visual_rejeita_json_incompleto_sem_cair_no_legado(tmp_path, monkeypatch):
    legacy = "```tsx\n" + _TSX_REVISAO.replace("ALVO_A", "ALVO_Z") + "\n```"
    resposta = '{"edits":[{"before":"ALVO_A","after":"x"' + "\n" + legacy
    uso, texto = _rodar_revisao(tmp_path, monkeypatch, resposta)
    assert uso["aplicou_correcao"] is False
    assert uso["revisao_rejeitada"] == "edits_invalidos"
    assert texto == _TSX_REVISAO


def test_revisar_visual_rejeita_edits_invalidos_sem_cair_no_legado(tmp_path, monkeypatch):
    legacy = "```tsx\n" + _TSX_REVISAO.replace("ALVO_A", "ALVO_Z") + "\n```"
    resposta = _json_edits([{"before": "ALVO_INEXISTENTE", "after": "x"}]) + "\n" + legacy
    uso, texto = _rodar_revisao(tmp_path, monkeypatch, resposta)
    assert uso["aplicou_correcao"] is False
    assert uso["revisao_rejeitada"] == "edits_invalidos"
    assert texto == _TSX_REVISAO


def test_revisar_visual_edicao_valida_seguida_de_ausente_nao_aplica(tmp_path, monkeypatch):
    uso, texto = _rodar_revisao(
        tmp_path, monkeypatch,
        _json_edits([
            {"before": "ALVO_A", "after": "ALVO_Z"},
            {"before": "ALVO_INEXISTENTE", "after": "x"},
        ]),
    )
    assert uso["aplicou_correcao"] is False
    assert uso["revisao_rejeitada"] == "edits_invalidos"
    assert texto == _TSX_REVISAO


@pytest.mark.parametrize("linguagem", ["tsx", ""])
def test_revisar_visual_preserva_tsx_completo_legado(tmp_path, monkeypatch, linguagem):
    legado = _TSX_REVISAO.replace("ALVO_A", "ALVO_LEGADO")
    uso, texto = _rodar_revisao(
        tmp_path, monkeypatch, f"```{linguagem}\n{legado}\n```",
    )
    assert uso["aplicou_correcao"] is True
    assert texto == legado


def test_json_de_edits_preserva_bytes_igual_ao_tsx_legado(tmp_path, monkeypatch):
    # CRLF no miolo e newline final LF para o legado (strip + "\n") reproduzir os bytes exatos.
    fixture = _TSX_REVISAO.rstrip("\n").replace("\n", "\r\n") + "\n"
    esperado = fixture.replace("ALVO_A", "ALVO_NOVO")

    base_json = tmp_path / "json"
    base_json.mkdir()
    uso_json, _ = _rodar_revisao(
        base_json, monkeypatch,
        _json_edits([{"before": "ALVO_A", "after": "ALVO_NOVO"}]),
        conteudo=fixture,
    )

    base_legado = tmp_path / "legado"
    base_legado.mkdir()
    uso_legado, _ = _rodar_revisao(
        base_legado, monkeypatch,
        "```tsx\n" + esperado + "\n```",
        conteudo=fixture,
    )

    assert uso_json["aplicou_correcao"] is True
    assert uso_legado["aplicou_correcao"] is True
    bytes_json = (base_json / "work" / "Episode.tsx").read_bytes()
    bytes_legado = (base_legado / "work" / "Episode.tsx").read_bytes()
    assert bytes_json == bytes_legado == esperado.encode("utf-8")
