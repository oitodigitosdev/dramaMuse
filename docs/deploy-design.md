# Releases isoladas e o caminho ativo

O operador usa `DRAMAMUSE_PROD=/caminho/ativo scripts/deploy.sh`. O wrapper usa `/caminho/ativo/.venv/bin/dramamuse` e o lock compartilhado. Esses callers precisam continuar vendo código e ambiente Python da mesma versão. A configuração operacional e os dados precisam sobreviver à falha da candidata.

## Alternativas consideradas

| Desenho | Caller e API | Estado mantido | Falha de instalação | Limite |
|---|---|---|---|---|
| Checkout e venv no lugar, com rollback guardado | Mesmo caminho; salvar HEAD e congelar ambiente antes de `checkout` | HEAD anterior, snapshot de venv, configuração preservada | Requer restaurar código e ambiente mesmo se a instalação abortar entre pacotes | Sem snapshot completo, reinstalar dependências anteriores é outra operação que pode falhar. Snapshot também ocupa disco e precisa proteger alterações locais |
| Releases isoladas e troca do link ativo | Mesmo caminho via link; candidata recebe remoto main, installer e healthcheck | Ativa imutável durante gates, candidata descartável, anterior retida | Ativa nunca foi alterada; somente candidata é descartada | Usa disco para várias releases. A primeira migração de uma pasta exige rename sob lock e restauração em erro |

A segunda alternativa evita instalar sobre a venv que está em uso. A release anterior já contém código e ambiente correspondentes. O rollback não precisa de rede, resolver dependências ou instalar de novo. A recusa de checkout sujo preserva `llm.py` operacional sem inventar política de merge desse arquivo.

## Contrato e estados

A fronteira pública é o shell e variáveis descritas em `DEPLOY.md`. `PROD` é absoluto. `REPO` contém uma branch `main`. Installer e healthcheck recebem somente o caminho da candidata e propagam exit não zero. A venv deve fornecer um CLI executável. O cleanup consulta o destino real do link ativo; retém a candidata quando esse destino corresponde a ela. Não usa uma flag volátil separada da troca do link. `BACKUP` identifica a pasta original retida na primeira migração.

A transição é ativa anterior, candidata preparada, candidata instalada, candidata verificada, ativa nova. Qualquer erro antes da última transição mantém ou restaura a ativa anterior. HUP, INT e TERM depois da troca retêm a nova release instalada; antes da troca restauram a anterior. A primeira migração também tem trap para restaurar a pasta renomeada. O lock cobre a transação completa. Os testes usam lock próprio e remotos locais. Nenhum teste precisa do wrapper ou dos dados vivos.

Os gates de instalação e teste rodam antes dos links de `.env` e `chaves`. Não leem configuração operacional. A troca final conecta a candidata à configuração retida sem copiar valores. Dados externos e cron não fazem parte da transação.

## Verificação e limites

`tests/test_deploy.py` executa o entrypoint shell contra Git real em fixtures. Confere falha de instalação, falha de healthcheck, recusa de `llm.py` alterado, disputa do lock, idempotência e retenção da release anterior. A CI instala dependências congeladas e executa a suíte com a rede desligada. `DEPLOY.md` contém o procedimento de rollback do link.

A comparação dos desenhos foi feita pelo owner sob o runtime adaptado de pstack. Cursor Task, arena com múltiplos modelos, control-cli, deslop e Comment Sicko não estão disponíveis nesta execução. A exploração serial não é um gate de diversidade. O coordenador exige revisão independente antes do merge. Shell real e fixtures substituem apenas a superfície de CLI, não produção, calibração editorial ou APIs pagas.

SIGKILL e queda de energia não executam traps. A primeira migração de pasta possui um intervalo entre reter a pasta original e ativar o link: uma interrupção não tratável ali deixa o caminho ativo ausente e exige restauração manual da pasta previous-* sob o mesmo lock. Uma troca entre links usa rename atômico e mantém uma release existente, mesmo sem cleanup. Não há garantia de disponibilidade contínua na primeira migração, recuperação automática de SIGKILL, nem durabilidade contra perda de energia.
