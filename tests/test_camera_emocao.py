"""Câmera emocional: plano compatível e movimento medido no MP4 real."""
import subprocess

import pytest
from PIL import Image, ImageDraw

from dramamuse import render
from dramamuse.audiovisual import PoliticaAV, medir


@pytest.mark.parametrize(('cena', 'perfil'), [
    ({'emocao': 'tensão'}, 'tensao'),
    ({'emocao': 'choque'}, 'tensao'),
    ({'estilo_voz': 'tense and shocked'}, 'tensao'),
    ({'emocao': 'revelação'}, 'revelacao'),
    ({'estilo_voz': 'quiet revelation'}, 'revelacao'),
    ({'emocao': 'alegria'}, 'neutra'),
    ({}, 'neutra'),
])
def test_mapeia_emocao_e_estilo_existente(cena, perfil):
    assert render.camera_da_cena(cena) == perfil
    assert render.camera_da_cena(cena, gancho=True) == 'gancho'
    assert render.camera_da_cena(cena, final=True) == 'revelacao'


def test_plano_preserva_contrato_e_nao_muda_chamada_legada():
    durs = [10.] * 7
    imagens = [f'imagem-{i:02}.png' for i in range(14)]
    cenas = [{'estilo_voz': 'tense'}] * 7
    antigo = render.planejar_tomadas(durs, imagens)
    novo = render.planejar_tomadas(durs, imagens, cenas=cenas)
    assert [{k: v for k, v in t.items() if k != 'camera'} for t in novo] == antigo
    assert novo[0]['camera'] == 'gancho'
    assert novo[1]['camera'] == 'tensao'
    assert novo[-1]['camera'] == 'revelacao'
    assert novo[-2]['camera'] == 'revelacao'
    assert all('camera' not in t for t in antigo)
    with pytest.raises(ValueError, match='cenas'):
        render.planejar_tomadas(durs, imagens, cenas=[])


def test_filtros_gancho_continua_movendo_depois_de_um_segundo_e_meio():
    filtro = render._filtro_tomada('zoom_in', 180, camera='gancho')
    assert 'min(on/45,1)' in filtro
    assert 'on/180' in filtro  # drift continua: gate amostra 20%, 50% e 80%
    assert 'sin(' in render._filtro_tomada('zoom_in', 180, camera='tensao')
    assert 'vignette=' in render._filtro_tomada('zoom_out', 180, camera='revelacao')
    assert render._filtro_tomada('zoom_in', 60) == render._filtro_tomada('zoom_in', 60, camera='neutra')


@pytest.mark.parametrize(('camera', 'movimento', 'duracao'), [
    ('gancho', 'zoom_in', 1.8), ('gancho', 'zoom_in', 6.),
    ('tensao', 'zoom_in', 4.), ('tensao', 'pan_left', 4.),
    ('revelacao', 'zoom_out', 6.), ('revelacao', 'pan_up', 4.),
])
def test_ffmpeg_real_aprova_gate_movimento(tmp_path, monkeypatch, camera, movimento, duracao):
    # Textura espacial fixa; toda mudança temporal vem da câmera do render.
    img = Image.new('RGB', (360, 640), '#202020')
    draw = ImageDraw.Draw(img)
    for y in range(0, 640, 24):
        for x in range(0, 360, 24):
            draw.rectangle((x, y, x + 12, y + 12), fill=(180, 100 + y % 150, 80 + x % 170))
    origem = tmp_path / 'imagem.png'
    img.save(origem)
    monkeypatch.setattr(render, 'W', 360)
    monkeypatch.setattr(render, 'H', 640)
    frames = round(duracao * render.FPS)
    render._rodar(['ffmpeg', '-y', '-v', 'error', '-loop', '1', '-i', str(origem),
                  '-vf', render._filtro_tomada(movimento, frames, camera=camera),
                  '-frames:v', str(frames), '-c:v', 'libx264', '-threads', '1',
                  '-pix_fmt', 'yuv420p', str(tmp_path / 'short.mp4')])
    probe = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                            '-show_entries', 'stream=nb_frames', '-of', 'csv=p=0',
                            str(tmp_path / 'short.mp4')], capture_output=True, text=True, check=True)
    assert int(probe.stdout.strip()) == frames
    checks, detalhes = medir(str(tmp_path), {}, {'tomadas': [
        {'duracao_s': duracao, 'movimento': movimento, 'camera': camera}
    ]}, [], PoliticaAV(movimento_obrigatorio=True))
    check = next(c for c in checks if c.nome == 'movimento_no_mp4')
    assert check.estado == 'PASS', detalhes['amostras_movimento']
