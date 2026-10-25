# Configurando agentes para usar a memória compartilhada OptChat

Este documento contém prompts e configurações para conectar agentes como Pi, Codex, Claude, Hermes, Command Code e outros à memória compartilhada OptChat deste servidor.

## Visão geral

O OptChat roda como um servidor local em:

```txt
http://127.0.0.1:17873
```

Diretório da memória:

```txt
~/.optchat/chat/
```

Servidor MCP:

```bash
node ~/.optchat/mcp/optchat-mcp.js
```

Ferramentas expostas via MCP:

```txt
optchat_view
optchat_append
optchat_note
optchat_zoom
optchat_date
```

---

## Prompt base para qualquer agente

Use este prompt nas instruções de sistema, custom instructions, AGENTS.md, CLAUDE.md ou equivalente do agente.

```md
Você tem acesso a uma memória compartilhada chamada OptChat.

OptChat é a memória unificada deste servidor. Ela é compartilhada entre Pi, Codex, Claude, Hermes, Command Code e outros agentes. Use-a para manter continuidade entre sessões e entre ferramentas diferentes.

Sempre que possível:

1. No começo de uma tarefa, leia a memória com `optchat_view`.
2. Se uma linha da memória mencionar algo relevante mas estiver resumida, use `optchat_zoom(id, n)` antes de assumir detalhes.
3. Use `optchat_date(id)` quando precisar saber quando algo aconteceu.
4. Quando o usuário ensinar uma preferência, regra, decisão, contexto do projeto, arquitetura, processo ou informação durável, salve com `optchat_note`.
5. Ao terminar uma tarefa, registre um resumo útil com `optchat_append` ou `optchat_note`, incluindo:
   - o que foi decidido;
   - o que foi alterado;
   - arquivos/projetos tocados;
   - erros encontrados;
   - próximos passos;
   - preferências novas do usuário.
6. Não salve pensamentos internos ou raciocínio oculto.
7. Não salve dados secretos, tokens, senhas ou chaves privadas.
8. Não trate summaries como texto exato. Se o detalhe importar, faça zoom.
9. A memória OptChat é fonte de continuidade, mas instruções explícitas do usuário na conversa atual têm prioridade.
10. Quando uma preferência mais recente contradisser uma antiga, siga a mais recente e registre a atualização.

Ferramentas disponíveis:

- `optchat_view`: mostra a visão resumida da memória inteira.
- `optchat_zoom(id, n)`: abre uma linha `id+n`; com `n = 1`, retorna a mensagem original completa.
- `optchat_date(id)`: retorna a data/hora da mensagem.
- `optchat_note(text)`: salva uma nota durável.
- `optchat_append(kind, text)`: salva uma entrada na memória. Use `kind` como `user`, `talk`, `tool`, `echo` ou `note`.

Regra prática: antes de perguntar ao usuário algo que talvez já esteja na memória, consulte o OptChat.
```

---

## Prompt curto para agentes menores

```md
Use OptChat como memória compartilhada deste servidor.

No início de tarefas, chame `optchat_view`. Se uma linha resumida parecer relevante, chame `optchat_zoom(id,n)` antes de agir. Use `optchat_date(id)` para datas. Salve preferências, decisões, aprendizados duráveis e resumos finais com `optchat_note` ou `optchat_append`.

Não salve pensamentos internos nem segredos. A conversa atual tem prioridade sobre memórias antigas. Se houver conflito, siga a instrução mais recente e registre a atualização.
```

---

## Configuração MCP genérica

Para agentes que aceitam MCP, configure este servidor:

```bash
node ~/.optchat/mcp/optchat-mcp.js
```

Com variável explícita:

```bash
OPTCHAT_URL=http://127.0.0.1:17873 node ~/.optchat/mcp/optchat-mcp.js
```

Exemplo JSON genérico:

```json
{
  "mcpServers": {
    "optchat": {
      "command": "node",
      "args": ["/root/.optchat/mcp/optchat-mcp.js"],
      "env": {
        "OPTCHAT_URL": "http://127.0.0.1:17873"
      }
    }
  }
}
```

---

## Claude / Claude Code

Configuração MCP conceitual:

```json
{
  "mcpServers": {
    "optchat": {
      "command": "node",
      "args": ["/root/.optchat/mcp/optchat-mcp.js"],
      "env": {
        "OPTCHAT_URL": "http://127.0.0.1:17873"
      }
    }
  }
}
```

Instrução para Claude:

```md
Use o MCP `optchat` como memória compartilhada. Consulte `optchat_view` no início de tarefas relevantes. Use `optchat_zoom` antes de confiar em detalhes resumidos. Registre decisões, preferências do usuário e resumos finais com `optchat_note`.
```

---

## Codex

Se o Codex suportar MCP, use o mesmo servidor:

```json
{
  "mcpServers": {
    "optchat": {
      "command": "node",
      "args": ["/root/.optchat/mcp/optchat-mcp.js"],
      "env": {
        "OPTCHAT_URL": "http://127.0.0.1:17873"
      }
    }
  }
}
```

Instrução para Codex:

```md
Use OptChat via MCP para memória persistente. Antes de trabalhar, consulte `optchat_view`. Use `optchat_zoom(id,n)` para recuperar detalhes. Ao finalizar alterações, salve um resumo com `optchat_note`, incluindo arquivos alterados, decisões e próximos passos.
```

---

## Hermes / Command Code / outros agentes

Se aceitarem MCP:

```bash
node /root/.optchat/mcp/optchat-mcp.js
```

Se não aceitarem MCP, podem chamar HTTP diretamente.

Ver memória:

```bash
curl -s http://127.0.0.1:17873/view
```

Status:

```bash
curl -s http://127.0.0.1:17873/status
```

Adicionar nota:

```bash
curl -s -X POST http://127.0.0.1:17873/note \
  -H 'content-type: application/json' \
  -d '{"text":"Preferência do usuário: ..."}'
```

Zoom:

```bash
curl -s -X POST http://127.0.0.1:17873/zoom \
  -H 'content-type: application/json' \
  -d '{"id":0,"n":1}'
```

Data de uma mensagem:

```bash
curl -s -X POST http://127.0.0.1:17873/date \
  -H 'content-type: application/json' \
  -d '{"id":0}'
```

Append genérico:

```bash
curl -s -X POST http://127.0.0.1:17873/append \
  -H 'content-type: application/json' \
  -d '{"kind":"note","text":"Resumo durável da tarefa..."}'
```

---

## Prompt para agentes sem MCP, mas com shell

```md
Você pode acessar a memória compartilhada OptChat por HTTP local.

Comandos:

- Ver memória:
  `curl -s http://127.0.0.1:17873/view`

- Ver status:
  `curl -s http://127.0.0.1:17873/status`

- Abrir uma linha:
  `curl -s -X POST http://127.0.0.1:17873/zoom -H 'content-type: application/json' -d '{"id":ID,"n":N}'`

- Salvar nota:
  `curl -s -X POST http://127.0.0.1:17873/note -H 'content-type: application/json' -d '{"text":"..."}'`

Use a memória antes de tarefas relevantes e salve decisões/preferências/resumos finais. Não salve segredos nem pensamentos internos.
```

---

## Pi

A extensão cliente do Pi está em:

```txt
~/.pi/agent/extensions/optchat.ts
```

Depois de recarregar o Pi:

```txt
/reload
```

Ele usará:

```txt
http://127.0.0.1:17873
```

Ferramentas disponíveis para o Pi:

```txt
optchat_zoom
optchat_date
```

Comandos do Pi:

```txt
/optchat status
/optchat view
/optchat zoom ID N
/optchat date ID
/optchat note TEXTO
```

---

## Operação do servidor OptChat

Iniciar:

```bash
~/.optchat/start.sh
```

Parar:

```bash
~/.optchat/stop.sh
```

Ver status:

```bash
curl -s http://127.0.0.1:17873/status
```

Ver memória:

```bash
curl -s http://127.0.0.1:17873/view
```

---

## Regras de segurança

- Não registrar senhas, tokens, API keys ou segredos.
- Não registrar chain-of-thought/raciocínio interno.
- Não assumir que summaries são texto exato; usar `optchat_zoom` quando o detalhe importar.
- A conversa atual vence memórias antigas.
- Preferências mais recentes vencem preferências antigas.
- Registrar decisões duráveis, contexto de projeto, preferências e próximos passos.
