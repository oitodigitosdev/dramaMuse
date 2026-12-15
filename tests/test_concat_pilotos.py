from pathlib import Path

import pytest

from dramamuse.utils import linha_concat


def test_concat_preserva_ambas_as_partes_com_apostrofo(tmp_path):
    pasta = tmp_path / "O'Brien"
    pasta.mkdir()
    from scripts import piloto_atlas as atlas, piloto_ficha as ficha

    parte = pasta / "it's late.mp3"
    atlas._silencio_mp3(parte, 1)
    for nome, unir in (("ficha", ficha._concatenar),
                       ("atlas", lambda partes, destino: atlas._concatenar_narracao(
                           partes, destino, 0.35))):
        destino = pasta / f"{nome}.mp3"
        unir([parte, parte], destino)
        assert ficha._duracao(destino) == pytest.approx(2.35 if nome == "atlas" else 2, abs=0.15)


def test_concat_recusa_nome_com_quebra_de_linha():
    with pytest.raises(ValueError, match="quebra de linha"):
        linha_concat(Path("cena\n2.mp3"))
