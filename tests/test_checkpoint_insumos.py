from dramamuse import recuperacao as rec


def preparar(tmp_path):
    pasta = str(tmp_path)
    rec.atualizar_insumos(pasta, ['fala'], {'tts': 'voz', 'imagens': 'prompt', 'legendas': 'marcas'})
    for etapa, nome, saida in [('tts', 'narracao.mp3', {'durs': [1]}),
                                ('imagens', 'imagem-01.png', {}),
                                ('legendas', 'legendas.srt', {}),
                                ('render', 'short.mp4', {})]:
        (tmp_path / nome).write_text('artefato')
        rec.marcar_ok(pasta, etapa, saida)
    return pasta


def test_mesmos_insumos_reusam_etapas(tmp_path):
    pasta = preparar(tmp_path)
    rec.atualizar_insumos(pasta, ['fala'], {'tts': 'voz', 'imagens': 'prompt', 'legendas': 'marcas'})
    assert all(rec.pode_pular(pasta, etapa) for etapa in rec.ETAPAS)


def test_roteiro_alterado_invalida_tudo(tmp_path):
    pasta = preparar(tmp_path)
    rec.atualizar_insumos(pasta, ['outra fala'], {'tts': 'voz', 'imagens': 'prompt'})
    assert not any(rec.pode_pular(pasta, etapa) for etapa in rec.ETAPAS)


def test_prompt_alterado_preserva_voz_e_legendas(tmp_path):
    pasta = preparar(tmp_path)
    rec.atualizar_insumos(pasta, ['fala'], {'imagens': 'novo prompt'})
    assert rec.pode_pular(pasta, 'tts') and rec.pode_pular(pasta, 'legendas')
    assert not rec.pode_pular(pasta, 'imagens') and not rec.pode_pular(pasta, 'render')


def test_legenda_alterada_preserva_voz_e_imagens(tmp_path):
    pasta = preparar(tmp_path)
    rec.atualizar_insumos(pasta, ['fala'], {'legendas': 'novas marcas'})
    assert rec.pode_pular(pasta, 'tts') and rec.pode_pular(pasta, 'imagens')
    assert not rec.pode_pular(pasta, 'legendas') and not rec.pode_pular(pasta, 'render')


def test_falha_imagens_invalida_render(tmp_path):
    pasta = preparar(tmp_path)
    rec.registrar_falha(pasta, 'imagens', RuntimeError('falha'))
    assert not rec.pode_pular(pasta, 'render')


def test_sem_checkpoint_anterior_preserva_artefatos(tmp_path):
    (tmp_path / "cena-01.png").write_text("img")
    rec.atualizar_insumos(str(tmp_path), ["fala"], {"imagens": "prompt"})
    assert (tmp_path / "cena-01.png").exists()
    estado = rec.carregar(str(tmp_path))
    assert estado["hash_roteiro"] and estado["hash_insumos"]["imagens"]
    assert rec.pode_pular(str(tmp_path), "imagens") is False
