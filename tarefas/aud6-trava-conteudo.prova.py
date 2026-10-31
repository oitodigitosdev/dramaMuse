"""Prova offline: .venv/bin/python tarefas/aud6-trava-conteudo.prova.py."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

BASE = '5bbce2a7637b7a463dc06b80cbd4c44e66fc46ae'
RAIZ = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RAIZ / 'src'), str(RAIZ / 'tests')]
from test_verificar import _episodio, _queimar_titulo
from dramamuse import verificar

saida = RAIZ / 'out' / 'aud6-prova'
saida.mkdir(parents=True, exist_ok=True)
os.environ['RV_CEREBRO'] = str(saida / 'cerebro')
# Sintetico PT: sem tocar em qualquer episodio da temporada.
pasta = saida / 's01e02-sintetico'
texto = 'NEVER TAKE THE TAPE'
if '--usar-existente' not in sys.argv or not (pasta / 'short.mp4').exists():
    _episodio(str(pasta))
    _queimar_titulo(str(pasta), texto, inicio=0, fim=6.66)
roteiro = json.loads((pasta / 'roteiro.json').read_text())
roteiro['gancho_tela'] = {'texto': texto}
roteiro['id'] = 's01e02'
(pasta / 'roteiro.json').write_text(json.dumps(roteiro))
ass = pasta / 'legendas.ass'
linhas = [linha for linha in ass.read_text().splitlines()
          if not (linha.startswith('Dialogue:') and ',Gancho,' in linha)]
# A forma legada de cinco campos e a que o verificador da base reconhecia.
linhas.append('Dialogue: 1,0:00:00.00,0:00:06.66,Gancho,NEVER TAKE THE TAPE')
ass.write_text('\n'.join(linhas) + '\n')

# Apenas o modulo verificar do HEAD original; demais dependencias locais.
fonte = subprocess.check_output(['git', 'show', BASE + ':src/dramamuse/verificar.py'], cwd=RAIZ, text=True)
spec = importlib.util.spec_from_loader('dramamuse._verificar_antes', loader=None)
antigo = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = antigo
exec(compile(fonte, 'verificar_antes.py', 'exec'), antigo.__dict__)
antes = antigo.verificar(str(pasta))
depois = verificar.verificar(str(pasta))

def resumo(rel):
    return {'ok': rel['ok'], 'falhas': [c['nome'] + ': ' + str(c['valor'])
                                      for c in rel['checagens'] if not c['ok']]}

prova = {'base': BASE,
         'antes': resumo(antes), 'depois': resumo(depois)}
(saida / 'comparacao.json').write_text(json.dumps(prova, ensure_ascii=False, indent=2))
print(json.dumps(prova, ensure_ascii=False, indent=2))
assert antes['ok'], prova
assert not depois['ok']
assert any(c['nome'] == 'titulo_fora_do_frame0' and not c['ok'] for c in depois['checagens'])
assert any(c['nome'] == 'aprovacao_juizes' and not c['ok'] for c in depois['checagens'])
