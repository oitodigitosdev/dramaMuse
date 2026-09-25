# Bíblia do folclore: temporada 1

**Aprovada pelo Jarvis em 25/09/2026.** As fontes marcadas ⚠️ ainda precisam ser conferidas antes de publicar o episódio que as usa (P4).

Versão 0.1, 25/09/2026. Destino: `DRAMAMUSE_DADOS/universo/biblia.md`, depois de aprovada. Requisito P4 da spec v2.3: toda criatura precisa de `fontes` (≥1 bibliográfica), e o `folklore_note` é escrito a partir desta ficha, nunca copiado de livro.

## Legenda de status das fontes
- **✅ localizada**: a obra ou artigo existe e o link foi encontrado em busca pública hoje. **Não li as obras inteiras nem conferi páginas.** Nenhuma página ou citação literal é dada aqui de propósito.
- **⚠️ fonte a confirmar**: referência provável (ex.: verbete de Câmara Cascudo) que **não verifiquei**. Precisa de conferência na edição física ou digital antes de ir para produção.
- **Regra**: o roteirista (LLM) só pode usar como "fato de folclore" o que está no **Resumo fiel**. Nada de datas, páginas ou citações.

## Fontes gerais (valem para várias criaturas)
- **Luís da Câmara Cascudo, *Dicionário do Folclore Brasileiro*.** Edição Global Editora, 12ª ed., ISBN 978-85-260-1507-4 (dados de livrarias; ✅ obra localizada). A 1ª edição é dos anos 1950 (⚠️ ano exato a confirmar). **Os verbetes citados abaixo como "Cascudo, Dicionário" estão todos ⚠️ a confirmar.**
- **Luís da Câmara Cascudo, *Geografia dos Mitos Brasileiros*.** Global Editora, ISBN 978-85-260-1729-0 (Google Books: <https://books.google.com/books/about/Geografia_dos_mitos_brasileiros.html?id=R7FcBAAAQBAJ>; ✅ obra localizada). Capítulos por criatura ⚠️ a confirmar.
- **Direitos autorais**: as obras de Cascudo (falecido em 1986) **não** estão em domínio público. Usar só fatos, com texto nosso. Nunca transcrever trechos.

## Regras gerais de representação e crédito cultural
1. **Crédito cultural no `folklore_note`**: nomear a tradição e a região ("from Tupi-Guarani oral tradition", "told along the Amazon's riverbanks", "a legend of rural Minas Gerais and São Paulo") sem atribuir a um povo específico conhecimento sagrado que não temos fonte para atribuir.
2. **Mitos de origem indígena** (Curupira, Boitatá, Mapinguari, Iara, Capelobo, Boto, Matinta Perera, esses dois últimos de tradição ribeirinha/cabocla amazônica):
   - não mostrar indígenas como monstros, "selvagens" ou cenário;
   - não usar cocares, pinturas corporais, rituais ou objetos sagrados como estética de terror;
   - nenhum nome de etnia real como vilã;
   - personagens indígenas, quando aparecerem, são pessoas completas (ex.: o ancião do S01E29, tratado com respeito e com voz própria);
   - o terror vem de quem **viola** as regras da floresta ou do rio, não da floresta ou do povo.
3. **Mitos com elementos afro-brasileiros** (Saci, em várias versões): **nenhum traço racial caricatural**. A representação visual é silhueta, sombra, fumaça e elementos-símbolo (gorro vermelho, cachimbo, redemoinho), sem tom de pele nem feições. Nunca usar termos como "negrinho" em prompt ou narração.
4. **Mitos de origem católica/ibérica** (Mula sem Cabeça, Lobisomem, Corpo-Seco): tratar a religiosidade popular com respeito. A Mula carrega uma leitura misógina (a mulher é punida, o padre não), então a narrativa pode mostrar esse desequilíbrio com olhar crítico, e **nunca** sexualizar.
5. **Sem menores de idade** (P13): mitos centrados em crianças ficam **fora da S01** (ver "Excluídas"). Personagens humanos são adultos; "grandchildren" só como "grown".
6. **Sem gore** (P13): ameaça por sugestão (som, sombra, rastro, cheiro). Nada de sangue explícito, mutilação ou decapitação descrita.
7. **Lugares reais permitidos** com "Original fiction inspired by Brazilian folklore." na descrição. Não difamar estabelecimentos nem pessoas reais identificáveis, não usar nomes de empresas e não dizer "true story".
8. **Animais reais**: o boto-cor-de-rosa (*Inia geoffrensis*) é espécie ameaçada. Nunca mostrar o animal real como vilão nem violência contra golfinhos; o "encantado" é a forma humana.

## Termos proibidos em QUALQUER prompt de imagem (reforço do P13)
`child, children, kid, kids, boy, girl, little boy, little girl, young boy, young girl, teen, teenager, minor, baby, toddler, schoolboy, schoolgirl, cute, chibi, doll-like, small child proportions, big head small body, menino, menina, criança, negrinho, moleque`, além de termos de gore: `gore, blood-soaked, dismembered, mutilated, decapitated, severed`.

---

## 1. Saci (Saci-Pererê): id `saci`
- **Resumo fiel**:
  - ser travesso de uma perna só, com gorro vermelho e cachimbo, associado a redemoinhos de vento;
  - faz pequenas maldades: esconde objetos, azeda o leite, dá nós em crinas de cavalos, assusta viajantes;
  - diz-se que pode ser capturado com uma peneira jogada sobre o redemoinho e preso numa garrafa;
  - perdendo o gorro, fica à mercê de quem o tomou.
  - (Síntese de conhecimento geral do mito e do inquérito de Lobato; conferir nas fontes.)
- **Região**: difundido no Brasil; forte no Sudeste rural (Vale do Paraíba/SP, Minas Gerais).
- **Fontes**:
  - Monteiro Lobato (org.), *O Sacy-Pererê: resultado de um inquérito* (1918), a partir do inquérito publicado no *Estadinho* (edição vespertina de *O Estado de S. Paulo*) entre janeiro e março de 1917. ✅ Localizada via estudos acadêmicos:
    - dissertação UFMS, "O inquérito sobre o Saci: no jornal e no livro, o trabalho de edição de Monteiro Lobato": <https://repositorio.ufms.br/handle/123456789/2945>
    - tese de Evandro Camargo (2006), "Um estudo comparativo entre O Sacy-Perêrê: resultado de um inquérito (1918) e O Saci (1921)": <https://monteirolobato.com/documentos/Tese-Evandro-Camargo-2006.pdf>
  - Reedição Globo 2008, ISBN 978-85-250-4550-8 (⚠️ dado via Wikipedia, a confirmar).
  - Cascudo, *Dicionário* e *Geografia*, verbete/capítulo Saci (⚠️ a confirmar).
- **Representação (decidida)**: **espírito não-humano, adulto e sem idade**. Nunca criança, nunca com traço racial.
  - Permitidos no prompt: `ageless one-legged forest spirit seen only as a shadowy silhouette`, `glowing ember eyes`, `a red cap floating in the dark`, `a dust whirlwind crossing a moonlit yard`, `thin curl of pipe smoke`, `knotted horse manes`, `a single footprint in the dust`, `tall gaunt shadow on a barn wall`.
  - Proibidos: todos os termos gerais + `black boy`, `dark-skinned boy`, `little`, `small`, `playful kid`, `smiling child`, qualquer descrição de pele ou lábios.
- **Evitar**: caricatura racial; o Saci "fofo" dos desenhos; o design do *Sítio do Picapau Amarelo* da TV (obra protegida).

## 2. Curupira: id `curupira`
- **Resumo fiel**: guardião da floresta e dos animais, de **pés virados para trás** (os rastros enganam quem o segue) e cabelos vermelhos como fogo. Castiga caçadores e lenhadores que abusam, fazendo-os se perder na mata. A tradição fala em oferendas (ex.: fumo) para aplacá-lo.
- **Região**: Amazônia e muitas regiões do país; origem tupi.
- **Fontes**:
  - "Curupira e Caipora: o papel dos seres elementais como guardiões da natureza", *Boletim do Museu Paraense Emílio Goeldi*. DOI <https://doi.org/10.1590/2178-2547-bgoeldi-2021-0095> e SciELO <https://www.scielo.br/j/bgoeldi/a/DhHSLwsm93pQvGjMW5PjZSr/?lang=pt> ✅
  - Tavares & Lima, "O Curupira: memória e identidade no mito amazônico", *Revista de Letras* (UFC), 2024: <https://periodicos.ufc.br/revletras/article/view/92286> ✅
  - "O mito Curupira desde a cosmovisão do interior amazônico", *Revista de Letras Juçara* (UEMA), v. 6, n. 2, 2022, DOI 10.18817/rlj.v6i2.2994: <https://ppg.revistas.uema.br/index.php/jucara/article/view/2994> ✅
  - Cascudo, *Geografia dos Mitos Brasileiros* (⚠️ capítulo a confirmar).
- **Representação (decidida)**: **guardião não-humano, adulto e sem idade**.
  - Permitidos: `ageless forest guardian glimpsed between roots`, `hair like living flame in the dark undergrowth`, `footprints in the mud pointing the wrong way`, `ember-red eyes low among the ferns`, `tall thin shadow with backward feet`, `vines knotting by themselves`.
  - Proibidos: termos gerais + `dwarf child`, `little`, `small boy`, `kid with red hair`, proporções infantis (cabeça grande, corpo pequeno).
  - A tradição fala de um ser pequeno. Nós mostramos proporção **ambígua** (sombra, rastro, fogo), nunca infantil.
- **Evitar**: vilanizar o Curupira. Ele é **protetor**, e o horror recai sobre quem viola a floresta.

## 3. Mula sem Cabeça: id `mula_sem_cabeca`
- **Resumo fiel**: mulher amaldiçoada (na versão mais difundida, por relação com um padre) que se transforma em mula sem cabeça, soltando fogo pelo pescoço e galopando pelas noites de quinta para sexta. Esconder unhas e dentes protegeria; tirar o freio desfaria o encanto.
- **Região**: difundida; interior de MG, GO, BA, SP.
- **Fontes**:
  - "A mula sem cabeça: uma análise comparativa entre duas versões da figura lendária dentro do imaginário coletivo sacro latino", Repositório Univ. de Évora: <https://rdpc.uevora.pt/rdpc/handle/10174/39807> ✅ (título conforme o repositório).
  - Cascudo, *Dicionário* (⚠️ a confirmar).
  - Estudos sobre misoginia na lenda apareceram em anais (Intercom 2017, UEG), mas ⚠️ não conferi título e autoria exatos.
- **Visual**: `headless black mule silhouette with fire pouring from the neck`, `sparks on cobblestones`, `scorched hoofprints`, `church at night`. Não mostrar a mulher em forma sexualizada.
- **Evitar**: moralismo contra a mulher; sexualização.

## 4. Boitatá: id `boitata`
- **Resumo fiel**: "cobra de fogo". Etimologia tupi usual *mboî* (cobra) + *tatá* (fogo) (⚠️ confirmar em Cascudo). Luz ou serpente luminosa que percorre campos e matas à noite, associada ao fogo-fátuo, protetora dos campos contra queimadas em algumas versões. É um dos registros mais antigos: carta de José de Anchieta de São Vicente (1560) que menciona o "baetatá" como coisa de fogo.
- **Região**: Sul (pampa gaúcho) e vários pontos do país; registro antigo no litoral de SP.
- **Fontes**:
  - José de Anchieta, *Cartas, informações, fragmentos históricos e sermões* (ed. 1933). PDF localizado: <http://etnolinguistica.wdfiles.com/local--files/biblio:anchieta-1933-cartas/anchieta_1933_cartas_mindlin.pdf> ✅. Obra localizada; **o trecho da carta de 1560 não foi conferido por mim** ⚠️.
  - Cascudo, *Geografia* (⚠️ a confirmar).
- **Visual**: `serpent of blue-white fire gliding through tall grass`, `low glowing light keeping pace with a truck on an empty highway`, `will-o'-the-wisp over wetlands`.
- **Evitar**: não usar datas na narração (P12). A carta de 1560 só entra no `folklore_note` como "one of the oldest written mentions, by a 16th-century Jesuit", sem ano exato.

## 5. Corpo-Seco: id `corpo_seco`
- **Resumo fiel**: homem muito ruim em vida (em muitas versões, que maltratou a própria mãe) que nem a terra aceita. O corpo seco e ressequido é rejeitado pela sepultura, vaga assombrando ou fica preso a uma árvore. Tradição católica popular ligada à "não morte".
- **Região**: Minas Gerais e São Paulo; há uma "Serra do Corpo-Seco" em Ituiutaba (MG).
- **Fontes**:
  - "Assombrações, catolicismo e 'não morte' nas narrativas do 'Corpo Seco'", *Revista Brasileira de História das Religiões* (UEM): <https://periodicos.uem.br/ojs/index.php/RbhrAnpuh/article/download/58416/751375153556/> ✅
  - "Serra do corpo-seco, Ituiutaba-MG: o lugar, a assombração e o mito popular a partir da geografia das representações", *Brazilian Journal of Development*, DOI <https://doi.org/10.34117/bjdv6n1-099> ✅
  - "Além do mal, aquém do bem: moral em narrativas orais referentes ao Corpo Seco", revista *Boitatá* (UEL): <https://ojs.uel.br/revistas/uel/index.php/boitata/article/view/30665> ✅
- **Visual**: `dry grey desiccated figure standing among fig roots`, `grave with freshly disturbed earth`, `cracked leathery hands`. Sem putrefação explícita.
- **Evitar**: gore e cadáver detalhado.

## 6. Lobisomem (brasileiro): id `lobisomem`
- **Resumo fiel**: homem que vira fera nas noites de sexta-feira (em versões populares, o sétimo filho homem, ou por maldição), percorre encruzilhadas e volta à forma humana ao amanhecer, às vezes marcado por feridas. Versão luso-brasileira da crença europeia, com traços regionais.
- **Região**: difundido (MG, Nordeste, interior).
- **Fontes**: Cascudo, *Dicionário* e *Geografia* (⚠️ a confirmar). O artigo do *Boletim Goeldi* acima cita "Lobisomem" entre entidades regionais (✅ menção localizada, sem aprofundamento).
- **Visual**: `gaunt wolf-like shape at a dirt crossroads`, `goat pen at dawn`, `a man's bandaged hand`. Sem cena de ataque sangrento.
- **Evitar**: estigmatizar "sétimo filho", doença ou deficiência como sinal do monstro.

## 7. Iara (Mãe-d'Água): id `iara`
- **Resumo fiel**: entidade das águas que encanta com o canto e atrai homens para o fundo do rio. O nome é de origem tupi. Há sobreposição com a Mãe-d'Água e com figuras europeias de sereia na forma popular atual.
- **Região**: Amazônia e rios do Norte; variantes em todo o país.
- **Fontes**: Cascudo, *Dicionário*, verbetes Iara / Mãe-d'Água (⚠️ a confirmar). O artigo do *Boletim Goeldi* cita a Mãe-d'Água entre entidades aquáticas (✅ menção).
- **Visual**: `a woman's shape beneath dark river water, only hair and eyes visible`, `ripples under a boat hull at night`, `moonlight on the river`. **Não sexualizar**, sem nudez.
- **Evitar**: a sereia loira europeizada como único padrão (⚠️ a discussão histórica sobre essa europeização não foi verificada; tratar só como escolha estética nossa); sexualização.

## 8. Boto (Boto-encantado): id `boto`
- **Resumo fiel**: o boto-cor-de-rosa que se transforma em homem elegante (terno e chapéu branco para esconder o orifício respiratório), aparece em festas, dança e seduz, e volta ao rio. Pode causar "encantamento", doença ou loucura.
- **Região**: Amazônia (rios e cidades ribeirinhas).
- **Fontes**: Candace Slater, *Dance of the Dolphin: Transformation and Disenchantment in the Amazonian Imagination*, University of Chicago Press, 1994, ISBN 978-0-226-76184-8: <https://press.uchicago.edu/ucp/books/book/chicago/D/bo3632345.html> ✅
- **Visual**: `man in a white suit and white hat at the edge of a river festival`, `wet footprints leading into the river`, `pink shape under murky water`.
- **Evitar**: conteúdo sexual; gravidez; "filho do boto" (tema que toca abuso e menores: fora); mostrar golfinhos reais feridos.

## 9. Mapinguari: id `mapinguari`
- **Resumo fiel**: criatura gigantesca, peluda, de cheiro insuportável, em muitas versões com um olho só e uma "boca na barriga", pés virados. Ruge e esvazia a mata.
- **Região**: Amazônia ocidental (Acre, Rondônia, Amazonas, Pará).
- **Fontes**:
  - David C. Oren (1993), "Did ground sloths survive to recent times in the Amazon region?", *Goeldiana Zoologia* (BHL: <https://biodiversitylibrary.org/item/219566>) ✅
  - David C. Oren (2001), "Does the endangered xenarthran fauna of Amazonia include remnant ground sloths?", *Edentata*, DOI <https://doi.org/10.2305/iviv9163> ✅
  - **Atenção**: a hipótese de preguiça-gigante sobrevivente é **controversa e minoritária**. Usar só como "one biologist believed…", nunca como fato.
- **Visual**: `towering shaggy red-furred shape between giant trees`, `tree trunk torn open at head height`, `birds fleeing a clearing`, `a single glinting eye in the dark`.
- **Evitar**: apresentar criptozoologia como ciência.

## 10. Pisadeira: id `pisadeira`
- **Resumo fiel**: velha magra, de unhas compridas, que espreita nos telhados e **pisa no peito** de quem dorme de barriga para cima e de estômago cheio. É lida como interpretação popular da paralisia do sono.
- **Região**: Sudeste (MG, SP), com variantes.
- **Fontes**: J. F. R. de Sá & S. A. Mota-Rolim, "Sleep Paralysis in Brazilian Folklore and Other Cultures: A Brief Review" (periódico ⚠️ a confirmar; possivelmente *Frontiers in Psychology*, 2016): <https://www.researchgate.net/publication/307922035_Sleep_Paralysis_in_Brazilian_Folklore_and_Other_Cultures_A_Brief_Review> ✅. Cascudo, *Dicionário* (⚠️ a confirmar).
- **Visual**: `long-nailed hand curling over roof tiles`, `a bedroom from above in moonlight`, `a gaunt shadow at the foot of the bed`.
- **Evitar**: persona dando conselho médico (P5); ridicularizar a velhice feminina.

## 11. Capelobo: id `capelobo`
- **Resumo fiel**: criatura das matas do Pará e Maranhão, com corpo peludo e focinho de tamanduá (em algumas versões), que ataca à noite. Citada entre entidades "donas" da floresta.
- **Região**: Pará, Maranhão.
- **Fontes**: citação em "Curupira e Caipora…", *Boletim Goeldi* (✅ menção como guardião, referindo Smith 1983). Cascudo, *Dicionário* (⚠️ a confirmar). **A descrição física detalhada é ⚠️ a confirmar.**
- **Visual**: `anteater-like tracks growing larger`, `shaggy hunched shape at the tree line`, `camp dogs staring into the dark`. Sem ataque explícito.
- **Evitar**: detalhar a parte do mito sobre "beber cérebro" (gore).

## 12. Matinta Perera: id `matinta_perera`
- **Resumo fiel**: assobio agudo na noite amazônica. Quem ouve deve prometer fumo, café ou comida "para amanhã", e no dia seguinte uma velha aparece para cobrar. A condição de Matinta seria transmitida quando a antiga morre.
- **Região**: Pará (Belém, Marajó, interior), Amazônia.
- **Fontes**: Cascudo, *Dicionário* (⚠️ a confirmar). **Nenhum artigo acadêmico localizado nesta rodada** ⚠️. Sugestão: buscar estudos da UFPA sobre narrativas orais paraenses.
- **Visual**: `a shape on a rooftop against a pale moon`, `a black bird on a clothesline`, `an old woman's silhouette at a wooden door at dawn` (sem feições caricatas).
- **Evitar**: reforçar acusação de bruxaria contra mulheres idosas, indígenas ou caboclas reais. A Matinta é entidade, não "a velha do bairro".

---

## Excluídas da S01 (conflito com P13)
- **Cuca**: o mito popular é centrado em ameaçar crianças que não dormem. Adaptar para adultos trairia o mito. Fora.
- **Papa-Figo**: as vítimas tradicionais são crianças. Fora.
- **Negrinho do Pastoreio**: criança escravizada; sensibilidade racial e de menor. Fora.
- **"Filho do boto"**: tema de gravidez e paternidade. Fora.

## Personagens e motivos recorrentes (ids usados em `continuidade`)
- `personagem:dona_benedita`: benzedeira idosa (adulta) de Minas Gerais que conhece as regras de proteção. Aconselha só sobre o sobrenatural, nunca saúde (P5).
- `personagem:ze_arlindo`: caminhoneiro de longa distância que entrega fitas e relata estradas.
- `objeto:gravador`: o gravador ou fitas cassete do narrador.
- `motivo:assobio`: o assobio da Matinta que invade as gravações a partir da segunda metade da temporada.
- `motivo:pegadas_viradas`: rastros ao contrário (Curupira/Mapinguari).
- `motivo:sexta_feira_noite`: noites de quinta para sexta (Mula/Lobisomem).
- `motivo:chapeu_branco`: o chapéu branco (Boto).

## Checklist de aprovação (Jarvis)
- [x] Resumos fiéis ok (ou correções)
- [ ] Fontes ⚠️ conferidas (principalmente os verbetes de Cascudo e o trecho da carta de Anchieta)
- [x] Fichas visuais de Saci e Curupira aprovadas
- [x] Lista de excluídas ok
- [x] Recorrentes ok
