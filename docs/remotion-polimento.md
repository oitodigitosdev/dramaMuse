# Polimento do Remotion

Status: em prova (09/12/2026). A dinâmica do Remotion fica como está: recortes sobre fundo,
carimbos, documentos, gráficos e legenda sincronizada. O que muda é o acabamento, para o
resultado parar de parecer amador. O render legado de tela cheia em ffmpeg não é o padrão.

## Veredito do Marcos (09/12) e o que os quadros mostram

Os quadros foram lidos no `avulso-2026-12-08-noite`, que já saiu com o código atual de produção.

| Defeito apontado | Onde aparece |
|---|---|
| imagem inteira em miniatura | cena cheia usada como cartão pequeno (06-noite) |
| recortes mal feitos | contorno creme grosso e irregular, sombra dura, "pingos" na borda inferior, fantasma duplicado |
| título sempre visível / competindo / não some | cabeçalho com sobretítulo em todo plano, do 1º ao último segundo |
| tipografia fora de quadro | palavra serifada gigante colidindo com o cabeçalho, título cortado na esquerda (quadro 1) |
| má distribuição | cartão de informação sobre o recorte, recorte cortado na borda, elementos sem eixo |
| destaque da legenda fora da fala | grupos atravessam o fim da frase ("Fog on the water Then you") |
| quadros quebrados | tela creme inteira em transição (2 vezes no 08-noite) |

## Regras de acabamento

1. **Zonas fixas da tela.** A tela tem três faixas, que não se sobrepõem:
   - cabeçalho (topo, 250–360 px);
   - palco, onde ficam os recortes e os elementos;
   - legenda (base).

   Todo elemento é posicionado dentro da sua faixa, com margem de segurança de 64 px.
   Nenhum elemento é cortado pela borda, a menos que o plano peça de propósito
   (sangria deliberada maior que 40% do elemento). Dois elementos não se sobrepõem mais de 8%.
2. **Título com entrada e saída.** O título do vídeo fica só no gancho (≤ 2,5 s). O cabeçalho
   de ato só aparece na virada de ato: entra, fica cerca de 1,5 s e sai. Fora disso, o
   cabeçalho fica vazio. O sobretítulo pequeno some de vez.
3. **Recorte limpo.** O alfa é tratado antes do render:
   - remover ilhas;
   - fechar furos;
   - erodir 1 px contra o halo;
   - suavizar a borda (1–2 px).

   Contorno único de 6 px, cor uniforme, e sombra de contato suave em vez de sombra dura.
   Nunca aparece uma segunda cópia do recorte deslocada.
4. **Tipografia.** No máximo duas famílias (a condensada do cabeçalho e a da legenda). A
   serifada gigante sobre o palco sai. Todo texto cabe na faixa dele: a fonte reduz até o
   mínimo e, se ainda não couber, quebra em 2 linhas. Nunca vaza da tela.
5. **Cartões e gráficos com moderação.** No máximo um cartão ou gráfico na tela ao mesmo
   tempo, sempre na zona do palco e sem cobrir o rosto do recorte. O estilo é de tinta e
   papel, não de widget de interface.
6. **Transições sem tela vazia.** Proibido quadro inteiro de uma cor só fora do corte para
   preto da virada (≤ 4 quadros). O flash tem opacidade máxima de 0,6.
7. **Legenda presa à fala.** Os grupos de palavras terminam no fim da frase. A palavra
   acende no tempo do provedor, com tolerância de 1 quadro.
8. **Movimento.** Easing em tudo: entradas por spring, saída mais rápida que a entrada.
   Nenhuma animação linear.

Cada regra ganha uma checagem no `--verificar` (ou um teste do kit) no PR que a implementa.

## Fora deste PR

- Gancho, tensão, virada e CTA/loop: ficam no roteiro (prompt e rubrica do Jev).
- Corte de silêncio entre falas: fica no áudio.

Os dois vão em PRs próprios.
