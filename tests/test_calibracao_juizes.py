"""Calibracao shadow dos juizes: matematica da correlacao e leitura sem rede.

Tudo offline: o HTTP e um duplo (`FakeHTTP`) e as notas entram por arquivo.
Nenhum teste aqui toca YouTube, token real, Buffer ou publicacao.
"""
import json
import sys

import pytest

from dramamuse import calibracao_juizes as cal

# Trecho real do formato que o `scripts/julgar_temporada.py` grava.
NOTAS_MD = """# Julgamento da temporada S01 — E16-E30

- Data: 2026-10-23T01:30+00:00

| ep | fonte | det | gancho_3s | reviravolta | loop_aberto | autenticidade | ligacao | regens | pass |
|---:|---|---|---|---|---|---|---|---:|---|
| E16 | arquivo (JSON) | PASS | 9 | 8 | 9 | 8 | PASS | 0 | PASS |
| E17 | arquivo (JSON) | PASS | 5 | 3 | 8 | 4 | PASS | 2 | FAIL |

## Arco

- Deterministico: PASS — 15 roteiros conferidos
- LLM: PASS (nota 8, minimo 7) — mesmo narrador

## Falhas (motivo curto)

- E17: llm: autenticidade_youtube: nota 4
"""


class FakeResposta:
    def __init__(self, corpo, status=200):
        self.corpo = corpo
        self.status_code = status

    def json(self):
        return self.corpo


class FakeHTTP:
    """Duplo minimo de `requests`: guarda as chamadas e devolve o combinado."""

    def __init__(self, token=None, analytics=None, views=None):
        self.token = token if token is not None else {"access_token": "acesso-falso"}
        self.analytics = analytics if analytics is not None else {"rows": []}
        self.views = views if views is not None else {"items": []}
        self.chamadas = []

    def post(self, url, **kwargs):
        self.chamadas.append(("post", url, kwargs))
        return FakeResposta(self.token)

    def get(self, url, **kwargs):
        self.chamadas.append(("get", url, kwargs))
        if "youtubeanalytics" in url:
            return FakeResposta(self.analytics)
        return FakeResposta(self.views)


def _cliente_e_token(tmp_path):
    cliente = tmp_path / "cliente.json"
    cliente.write_text(json.dumps({"installed": {"client_id": "id", "client_secret": "s"}}),
                       encoding="utf-8")
    token = tmp_path / "token.json"
    token.write_text(json.dumps({"refresh_token": "refresh"}), encoding="utf-8")
    return str(cliente), str(token)


def _metricas(n=6):
    return {f"S01E{n0:02d}": {"views": 100 * n0, "retencao": 30.0 + n0}
            for n0 in range(16, 16 + n)}


# --- Spearman (Python puro) ---------------------------------------------------

def test_spearman_positivo_perfeito():
    assert cal.spearman([1, 2, 3, 4, 5], [10, 20, 30, 40, 50]) == 1.0


def test_spearman_inverso_perfeito():
    assert cal.spearman([1, 2, 3, 4, 5], [50, 40, 30, 20, 10]) == -1.0


def test_spearman_empates_no_posto_medio():
    # ranks de y: 1, 2, 3.5, 3.5 -> rho = 4.5 / sqrt(5 * 4.5)
    assert cal.spearman([1, 2, 3, 4], [1, 2, 3, 3]) == pytest.approx(0.9487, abs=1e-4)


def test_spearman_ignora_pares_vazios_e_curtos():
    assert cal.spearman([1, 2, None, 4], [10, None, 30, 40]) is None
    assert cal.spearman([1, 1, 1], [1, 2, 3]) is None  # constante: indefinido


def test_veredito_limiares():
    assert cal.veredito(4, 0.99) == "amostra pequena"
    assert cal.veredito(5, 0.8) == "prevê"
    assert cal.veredito(5, 0.2) == "não prevê"
    assert cal.veredito(10, -0.9) == "não prevê"
    assert cal.veredito(10, None) == "não se aplica"


# --- leitura das notas --------------------------------------------------------

def test_le_tabela_do_julgar_temporada(tmp_path):
    caminho = tmp_path / "notas.md"
    caminho.write_text(NOTAS_MD, encoding="utf-8")
    notas = cal.ler_notas(str(caminho))
    assert set(notas) == {"S01E16", "S01E17"}
    assert notas["S01E16"] == {"gancho": 9.0, "reviravolta": 8.0,
                               "toque_humano": 8.0, "arco": 8.0}
    assert notas["S01E17"]["gancho"] == 5.0
    assert notas["S01E17"]["toque_humano"] == 4.0


def test_le_json_de_notas_e_normaliza_ep(tmp_path):
    caminho = tmp_path / "notas.json"
    caminho.write_text(json.dumps({"episodios": [
        {"ep": "e16", "gancho_3s": 9, "reviravolta": 8,
         "autenticidade_youtube": 7},
        {"ep": "S01E17", "gancho": 5, "coerencia_arco": 6},
    ]}), encoding="utf-8")
    notas = cal.ler_notas(str(caminho))
    assert notas["S01E16"] == {"gancho": 9.0, "reviravolta": 8.0,
                               "toque_humano": 7.0}
    assert notas["S01E17"] == {"gancho": 5.0, "arco": 6.0}


def test_videos_do_cerebro_so_episodio_no_ar(tmp_path):
    (tmp_path / "s01e11.md").write_text(
        "Status: no ar. YouTube https://www.youtube.com/shorts/OPDFav55J18\n",
        encoding="utf-8")
    (tmp_path / "s01e12.md").write_text(
        "Status: proximo. YouTube https://www.youtube.com/shorts/AAAAAAAAAAA\n",
        encoding="utf-8")
    assert cal.videos_do_cerebro(str(tmp_path)) == {"S01E11": "OPDFav55J18"}


def test_videos_do_cerebro_pasta_ausente_nao_levanta(tmp_path):
    assert cal.videos_do_cerebro(str(tmp_path / "nao-existe")) == {}


# --- YouTube: token e metricas ------------------------------------------------

def test_sem_token_analytics_vira_motivo_curto(tmp_path):
    resposta = cal.metricas_youtube(
        ["abcdefghijk"], cliente=str(tmp_path / "nao.json"),
        token=str(tmp_path / "nao.json"), http=FakeHTTP())
    assert resposta["ok"] is False
    assert resposta["erro"] == cal.MOTIVO_SEM_TOKEN
    assert resposta["metricas"] == {}


def test_token_recusado_nao_levanta(tmp_path):
    cliente, token = _cliente_e_token(tmp_path)
    http = FakeHTTP(token={"error": "invalid_grant"})
    resposta = cal.metricas_youtube(["abcdefghijk"], cliente=cliente, token=token, http=http)
    assert resposta["ok"] is False
    assert "refresh do token recusado" in resposta["erro"]


def test_metricas_do_analytics_por_video(tmp_path):
    cliente, token = _cliente_e_token(tmp_path)
    http = FakeHTTP(analytics={
        "columnHeaders": [{"name": "video"}, {"name": "views"},
                          {"name": "averageViewDuration"},
                          {"name": "averageViewPercentage"},
                          {"name": "likes"}, {"name": "shares"}],
        "rows": [["abcdefghijk", 1200, 32, 41.5, 10, 3]],
    })
    resposta = cal.metricas_youtube(["abcdefghijk"], cliente=cliente,
                                    token=token, http=http)
    assert resposta["ok"] is True
    assert resposta["metricas"]["abcdefghijk"] == {
        "views": 1200.0, "retencao": 41.5, "duracao_media": 32.0}
    get = [c for c in http.chamadas if c[0] == "get"][0]
    assert get[2]["params"]["filters"] == "video==abcdefghijk"


def test_data_api_de_views_sem_chave_nao_levanta(monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    resposta = cal.views_data_api(["abcdefghijk"], http=FakeHTTP())
    assert resposta["ok"] is False
    assert "YOUTUBE_API_KEY ausente" in resposta["erro"]


def test_data_api_de_views_com_chave(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "chave-falsa")
    http = FakeHTTP(views={"items": [{"id": "abcdefghijk",
                                      "statistics": {"viewCount": "987"}}]})
    resposta = cal.views_data_api(["abcdefghijk"], http=http)
    assert resposta["metricas"] == {"abcdefghijk": {"views": 987.0}}


# --- relatorio ----------------------------------------------------------------

def _notas_e_metricas(tmp_path, n=6, arco=8.0):
    notas = {}
    metricas = {}
    for indice in range(n):
        ep = f"S01E{16 + indice:02d}"
        nota = 4.0 + indice  # cresce junto com views e retencao
        notas[ep] = {"gancho": nota, "reviravolta": nota,
                     "toque_humano": nota, "arco": arco}
        metricas[ep] = {"views": 100 * (indice + 1),
                        "retencao": 20.0 + 5 * indice}
    caminho_notas = tmp_path / "notas.json"
    caminho_notas.write_text(json.dumps({"episodios": notas}), encoding="utf-8")
    caminho_metricas = tmp_path / "metricas.json"
    caminho_metricas.write_text(json.dumps({"episodios": metricas}), encoding="utf-8")
    return str(caminho_notas), str(caminho_metricas)


def test_relatorio_completo_offline(tmp_path):
    notas, metricas = _notas_e_metricas(tmp_path)
    saida = cal.gerar_relatorio(str(tmp_path / "out"), notas=notas,
                                metricas=metricas, usar_youtube=False)
    assert saida["relatorio"]["n_cruzados"] == 6
    assert saida["relatorio"]["juizes"]["gancho"]["rho_retencao"] == 1.0
    assert saida["relatorio"]["juizes"]["gancho"]["veredito"] == "prevê"
    assert saida["relatorio"]["juizes"]["arco"]["veredito"] == "não se aplica"
    assert (tmp_path / "out" / "calibracao-juizes" / "relatorio.md").is_file()
    json_gerado = json.loads((tmp_path / "out" / "calibracao-juizes" /
                              "relatorio.json").read_text(encoding="utf-8"))
    assert json_gerado["juizes"]["gancho"]["n"] == 6
    assert json_gerado["juizes"]["gancho"]["rho_views"] == 1.0


def test_amostra_pequena_quatro_episodios(tmp_path):
    notas, metricas = _notas_e_metricas(tmp_path, n=4)
    saida = cal.gerar_relatorio(str(tmp_path / "out"), notas=notas,
                                metricas=metricas, usar_youtube=False)
    vereditos = {j: d["veredito"] for j, d in saida["relatorio"]["juizes"].items()}
    assert set(vereditos.values()) == {"amostra pequena"}


def test_sem_analytics_avisa_e_ainda_grava(tmp_path):
    notas, _ = _notas_e_metricas(tmp_path)
    saida = cal.gerar_relatorio(str(tmp_path / "out"), notas=notas,
                                cliente=str(tmp_path / "nao.json"),
                                token=str(tmp_path / "nao.json"),
                                pasta_temporada=str(tmp_path / "sem-cerebro"))
    assert any(aviso.startswith("analytics indisponivel:") for aviso in saida["avisos"])
    assert saida["relatorio"]["n_cruzados"] >= 0
    assert (tmp_path / "out" / "calibracao-juizes" / "relatorio.md").is_file()
    assert "analytics indisponivel:" in (tmp_path / "out" / "calibracao-juizes" /
                                         "relatorio.md").read_text(encoding="utf-8")


def test_analytics_sem_linhas_nao_se_diz_fonte_analytics(tmp_path, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    cliente, token = _cliente_e_token(tmp_path)
    notas = tmp_path / "notas.json"
    notas.write_text(json.dumps({"episodios": {
        "S01E16": {"gancho": 9, "reviravolta": 8}}}), encoding="utf-8")
    metricas = tmp_path / "metricas.json"
    metricas.write_text(json.dumps({"episodios": {
        "S01E16": {"video_id": "Au3Lur-Gkss", "views": 53}}}), encoding="utf-8")
    saida = cal.gerar_relatorio(str(tmp_path / "out"), notas=str(notas),
                                metricas=str(metricas), cliente=cliente,
                                token=token, http=FakeHTTP(analytics={"rows": []}))
    assert any(aviso.startswith("analytics sem dados para: S01E16")
               for aviso in saida["avisos"])
    markdown = (tmp_path / "out" / "calibracao-juizes" / "relatorio.md").read_text(
        encoding="utf-8")
    assert "YouTube Analytics (token" not in markdown
    assert "metricas.json" in markdown
    assert saida["relatorio"]["juizes"]["gancho"]["n_views"] == 1


def test_sem_notas_ainda_grava_relatorio(tmp_path):
    saida = cal.gerar_relatorio(str(tmp_path / "out"), usar_youtube=False)
    assert any("notas dos juizes ausentes" in aviso for aviso in saida["avisos"])
    assert saida["relatorio"]["n_cruzados"] == 0
    assert saida["resumo"].startswith("calibracao juizes: n=0")


def test_cli_notas_inexistentes_nao_falha(tmp_path, monkeypatch):
    from dramamuse import cli

    destino = tmp_path / "report"
    monkeypatch.setattr(sys, "argv", [
        "dramamuse", "--out", str(tmp_path / "out"), "--calibrar-juizes",
        "--calibracao-notas", str(tmp_path / "nao-existe.md"),
        "--calibracao-saida", str(destino)])
    cli.main()  # nao levanta
    assert (destino / "relatorio.md").is_file()
    assert (destino / "relatorio.json").is_file()


def test_cli_calibrar_juizes_escreve_relatorio(tmp_path, monkeypatch):
    from dramamuse import cli

    notas, metricas = _notas_e_metricas(tmp_path)
    monkeypatch.setattr(sys, "argv", [
        "dramamuse", "--out", str(tmp_path / "out"), "--calibrar-juizes",
        "--calibracao-notas", notas, "--calibracao-metricas", metricas])
    cli.main()
    assert (tmp_path / "out" / "calibracao-juizes" / "relatorio.json").is_file()
