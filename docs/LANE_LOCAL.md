# Lane local no desktop

A lane roda o wrapper vivo do job EN da VPS no PC. O pin `30fe25109013dc48e6c0f645b54da29f0049ff03` (tag `lane-e21-candidate`) traz retomada EN, Runware (diagnóstico + serial), âncoras longas em tomadas da mesma imagem e karaoke com pausa em sílaba `\kf` vazia. A produção permanece no commit da `main`; preparar ou executar esta lane não faz deploy. O wrapper é a cópia viva conferida pelo sha256 `89f10e74ff9dc41a02d30731bb836c3a7dc3edc0d6d7a4881b04a42f399e5ac7`. Esta ferramenta não publica, não altera a VPS e não grava a fila oficial.

O estado fica em `~/.local/share/dramamuse-lane`. O comando fica em `~/.local/bin/dramamuse-lane`.

## Preparar

`dramamuse-lane preparar` adota o rootfs já construído em `/tmp/dramamuse-local-lane-prototype/rootfs`. A cópia usa `unshare --user --map-auto --map-root-user --mount` porque o protótipo tem um dono em subuid. O protótipo permanece no lugar. Se a cópia não puder ler esse arquivo, mova com o mesmo `unshare` para `~/.local/share/dramamuse-lane/rootfs` e rode de novo. Não use o diretório em `/tmp` como instalação.

O mesmo comando instala o CPython 3.13.13 em `/opt/python` do rootfs com o `uv` 0.13.7, exporta o pin, cria o venv com `uv sync --frozen --no-install-project` e grava um `.pth` que aponta para `/projetos/dramaMuse-prod/src`. Repetir `preparar` não refaz rootfs nem venv e não apaga `dados/out`.

`preparar`, `doctor` e `run` pegam o lock `lane.lock` na raiz da lane, no host, antes de mudar disco ou abrir o sandbox. O lock `/tmp/dramamuse.lock` do wrapper continua só dentro do tmpfs e não vale entre dois processos do host. O segundo comando sai na hora com `LOCK_OCUPADO` e não chama o wrapper. `run` chama o doctor por dentro do mesmo lock.

O pin tem de bater com a árvore git do commit `30fe25109013dc48e6c0f645b54da29f0049ff03` antes de qualquer import. Entram modo, blob e symlink. O marcador `.pin-sha`, o ponto `.venv`, e o `.env` vazio são extras conhecidos. Bytecode fora do commit é recusado. Arquivo a mais, a menos ou com outro conteúdo é `PIN_DIVERGENTE`. `doctor` e `run` não reparam. `preparar` reexporta o archive e preserva `dados/out`.

Dentro do sandbox os caminhos são os da VPS. `/projetos/dramaMuse-prod` e o rootfs entram só leitura no run. `/projetos/dramaMuse-dados` entra leitura e escrita. A temporada é uma cópia privada, sem `.git`, montada só leitura. `/tmp` é tmpfs. `HOME` é um diretório privado.

A biblioteca `musica/` do pin, incluindo os créditos, entra somente leitura em `/projetos/dramaMuse-dados/musica`. Assim o diretório de trabalho privado encontra as faixas versionadas sem copiar a biblioteca da VPS.

Não há `--episodio` nesta versão. O episódio inicial é o `Status: proximo` da cópia. Nesta temporada isso é `s01e21`. Outra lane usa outro `--raiz` e não mexe na cópia já feita.

## Env e auth

O arquivo `~/.local/share/dramamuse-lane/env` nasce vazio de valores, modo `0600`. Preencha só nomes da allowlist, um `NOME=valor` por linha, sem `export` e sem nome repetido. Esse é o formato que `carregar_dotenv` aplica. A ferramenta monta esse arquivo em `/projetos/dramaMuse-dados/.env` e mascara o `.env` do pin com um arquivo vazio. Ela não coloca valor em `--setenv`. O doctor interno chama `carregar_dotenv` antes de `tem_chave_roteiro` e só imprime `0` ou `1`.

Nomes de Buffer, Cloudinary, S3, Slack, Telegram, META e qualquer nome desconhecido recusam o comando antes do sandbox. As flags `DRAMAMUSE_AUTO_AGENDAR`, `DRAMAMUSE_AVISO` e `DRAMAMUSE_AUTO_PROXIMO` ficam em `0`. O perfil é `en_folclore`. O teto é `DRAMAMUSE_MAX_REQUESTS=100`.

Se `~/.commandcode/auth.json` existir, o run monta só esse arquivo, só leitura, em `/root/.commandcode/auth.json`. O doctor não abre o JSON. A existência no host não zera pendência. Quem zera a pendência de roteiro é o booleano `tem_chave_roteiro` impresso de dentro do sandbox. `~/.hermes` e `~/.codex` não são montados; dentro do sandbox o `HOME` é a home falsa da lane.

## Doctor, run, status, abrir

`doctor` e `run` usam o mesmo portão. Com o env sem valores, o doctor ainda prova a estrutura e o dry-run (`SELECIONADO s01e21` e `AGENDARIA`). Isso não gasta API e não é job real. O exit é `2` enquanto faltar `RUNWARE_API_KEY`, `GEMINI_API_KEY`, `TYPESAFE_API_KEY` ou credencial de roteiro. `run` imprime `RUN_NAO_COMECOU` e não chama o wrapper de geração.

Exit `0` do doctor significa portão estrutural e nomes presentes. O job real só começa no `run` depois desse exit. Não existe `--publicar`.

E11 a E16 são recusados pela ferramenta, com o `congelados` do pin, antes do wrapper. Os bytes do wrapper não mudam.

`status` lê o manifesto, o último recibo e `recibo-real.json`. `JOB_REAL sim` só sai quando esse arquivo guarda `estado=concluido`, `rc=0`, `agendar_desligado` verdadeiro e `verificacao=aprovado`. Um doctor posterior não apaga o recibo real. `abrir` entrega um `short.mp4` local ao `xdg-open`. Sem vídeo, `abrir` sai `2` com `SEM_VIDEO`. Os dois não chamam API e não sobem servidor.

O `run` com `rc` do wrapper diferente de zero nunca fica concluído. Com `rc` zero, a ferramenta procura `out/*/temporada.json` cujo `id` é o episódio da lane. Não escolhe o `short.mp4` mais novo. Chama `temporada.avaliar_saida` do pin, que confere o recibo, o hash e o roteiro. Journal `publicacao.json` ou `publicacao-tentativa.json` nessa pasta, outro id, vídeo ausente ou avaliação reprovada devolvem erro. `agendar_desligado` só fica verdadeiro se a stdout tiver a linha real `AGENDAR_DESLIGADO <id> DRAMAMUSE_AUTO_AGENDAR=0` e a avaliação passar. `JA_GERADO <id>` é outro caminho. Ele não agenda e não marca job concluído. A pasta existente ainda precisa passar na avaliação.

Se `/tmp/dramamuse-local-lane-design/wrapper-vivo.sh` não estiver no host, o bootstrap usa a cópia em `tests/fixtures/lane-local/` com o mesmo sha256. Os bytes não mudam.

## Adotar uma voz já sintetizada

`dramamuse-lane-validacao-2 adotar-voz --origem ~/.local/share/dramamuse-lane` copia a narração concluída de outra lane instalada para o episódio inicial desta lane. O comando não chama provedor, não roda o wrapper e não publica. A origem permanece no lugar, inclusive o esgotamento de imagens e o journal de orçamento.

O destino precisa ser o mesmo episódio e o perfil `en_folclore`, com o checkpoint de TTS já semeado e sem render nem publicação. A ferramenta confere as falas, o áudio com o FFmpeg do rootfs e o hash real dos insumos (`vozes_personagem` do pin e `voz` nula). Só então chama `recuperacao.marcar_ok` numa cópia e promove essa cópia com rename. O recibo completo fica em `state/provas`. Uma repetição da mesma adoção não muda bytes nem cria outro backup.

`doctor` e `run` recusam `ADOCAO_INCOMPLETA` ou áudio adulterado antes do wrapper. Eles não caem para uma síntese Gemini. Depois do wrapper com código 0, a lane anota o resumo com `manifesto.atualizar` e, se o manifesto mudou, roda `--verificar` de novo sem rede. O recibo final diz `VOZ_REAPROVEITADA sim` e `GERACAO_INTEGRAL_NOVA nao`.

Para instalar esta versão na lane de validação, a partir deste checkout e sem adotar ainda:

```
DRAMAMUSE_LANE_RAIZ=$HOME/.local/share/dramamuse-lane-validacao-2 \
DRAMAMUSE_LANE_BIN=$HOME/.local/bin/dramamuse-lane-validacao-2 \
python3 scripts/dramamuse_lane.py preparar
```

`preparar` numa lane já pronta reaproveita rootfs, pin e venv e substitui a cópia em `bin/dramamuse_lane.py`. Não use esse comando na lane de produção.

## O que esta lane não faz

Não instala pacote em `/usr` do host, não usa sudo, Docker, cron nem serviço. Não lê `.env` da VPS. Não copia credencial de publicação. `curl` e `git` do rootfs ficam fora do `PATH` do run. Não há proxy, firewall nem `sitecustomize`.

O pin é conferido contra a árvore Git em cada portão, sem cache de integridade. Arquivos de bytecode fora do commit também recusam o run antes do import. `preparar` reexporta um pin divergente e preserva `dados/out`.
