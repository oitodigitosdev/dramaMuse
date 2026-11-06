# Lane local no desktop

A lane roda o mesmo job EN da VPS no PC. O código executado é o pin `e31a4d8000c968082259e91361fe122909b1805c`. O wrapper é a cópia viva conferida pelo sha256 `89f10e74ff9dc41a02d30731bb836c3a7dc3edc0d6d7a4881b04a42f399e5ac7`. Esta ferramenta não publica, não altera a VPS e não grava a fila oficial.

O estado fica em `~/.local/share/dramamuse-lane`. O comando fica em `~/.local/bin/dramamuse-lane`.

## Preparar

`dramamuse-lane preparar` adota o rootfs já construído em `/tmp/dramamuse-local-lane-prototype/rootfs`. A cópia usa `unshare --user --map-auto --map-root-user --mount` porque o protótipo tem um dono em subuid. O protótipo permanece no lugar. Se a cópia não puder ler esse arquivo, mova com o mesmo `unshare` para `~/.local/share/dramamuse-lane/rootfs` e rode de novo. Não use o diretório em `/tmp` como instalação.

O mesmo comando instala o CPython 3.13.13 em `/opt/python` do rootfs com o `uv` 0.13.7, exporta o pin, cria o venv com `uv sync --frozen --no-install-project` e grava um `.pth` que aponta para `/projetos/dramaMuse-prod/src`. Repetir `preparar` não refaz rootfs nem venv e não apaga `dados/out`.

Dentro do sandbox os caminhos são os da VPS. `/projetos/dramaMuse-prod` e o rootfs entram só leitura no run. `/projetos/dramaMuse-dados` entra leitura e escrita. A temporada é uma cópia privada, sem `.git`, montada só leitura. `/tmp` é tmpfs. `HOME` é um diretório privado.

Não há `--episodio` nesta versão. O episódio inicial é o `Status: proximo` da cópia. Nesta temporada isso é `s01e21`. Outra lane usa outro `--raiz` e não mexe na cópia já feita.

## Env e auth

O arquivo `~/.local/share/dramamuse-lane/env` nasce vazio de valores, modo `0600`. Preencha só nomes da allowlist. A ferramenta monta esse arquivo em `/projetos/dramaMuse-dados/.env` e mascara o `.env` do pin com um arquivo vazio. Ela não coloca valor em `--setenv`.

Nomes de Buffer, Cloudinary, S3, Slack, Telegram, META e qualquer nome desconhecido recusam o comando antes do sandbox. As flags `DRAMAMUSE_AUTO_AGENDAR`, `DRAMAMUSE_AVISO` e `DRAMAMUSE_AUTO_PROXIMO` ficam em `0`. O perfil é `en_folclore`. O teto é `DRAMAMUSE_MAX_REQUESTS=100`.

Se `~/.commandcode/auth.json` existir, o run monta só esse arquivo, só leitura, em `/root/.commandcode/auth.json`. O doctor não abre o JSON. A existência no host não zera pendência. Quem zera a pendência de roteiro é o booleano `tem_chave_roteiro` impresso de dentro do sandbox. `~/.hermes` não é montado.

## Doctor, run, status, abrir

`doctor` e `run` usam o mesmo portão. Com o env sem valores, o doctor ainda prova a estrutura e o dry-run (`SELECIONADO s01e21` e `AGENDARIA`). Isso não gasta API e não é job real. O exit é `2` enquanto faltar `RUNWARE_API_KEY`, `GEMINI_API_KEY`, `TYPESAFE_API_KEY` ou credencial de roteiro. `run` imprime `RUN_NAO_COMECOU` e não chama o wrapper de geração.

Exit `0` do doctor significa portão estrutural e nomes presentes. O job real só começa no `run` depois desse exit. Não existe `--publicar`.

E11 a E16 são recusados pela ferramenta, com o `congelados` do pin, antes do wrapper. Os bytes do wrapper não mudam.

`status` lê o manifesto e o último recibo. `abrir` entrega o `short.mp4` local ao `xdg-open`. Os dois não chamam API e não sobem servidor. Sem vídeo, `abrir` sai `2` com `SEM_VIDEO`.

O segundo `run`, com `out/` já íntegro, segue o wrapper. A saída `JA_GERADO` não chama provedor.

## O que esta lane não faz

Não instala pacote em `/usr` do host, não usa sudo, Docker, cron nem serviço. Não lê `.env` da VPS. Não copia credencial de publicação. `curl` e `git` do rootfs ficam fora do `PATH` do run. Não há proxy, firewall nem `sitecustomize`.
