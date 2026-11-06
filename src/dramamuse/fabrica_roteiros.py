"""Roteiros autorados da temporada (E16-E30): prosa unica por episodio, sem molde.

O escritor local da fabrica nao e um LLM e nao pode ser um molde: cada episodio
tem falas escritas a mao, fiéis a premissa de `docs/canal-en/S01.json`, com o
mesmo narrador (o caminhoneiro, 1a pessoa, cabine e gravador) e o fio do arco
(fitas sem remetente, o assobio chegando nele, a voz dele na ultima fita).

Contrato que cada episodio cumpre (medido por `juizes.julgar_episodio` e
`juizes.julgar_ligacao`, nao por confianca) — e ele e o **contrato v2.3
congelado** (`CONTRATO_DO_CORPUS`), nao o vigente: E16-E20 foi ao ar nesse
formato e as falas publicadas nao se reescrevem. O formato longo do contrato
v2.4 (230-260 palavras, ~2:20) vale para o roteiro novo e para o roteiro
aprovado no segundo cerebro (E21-E30, 237-259 palavras):

- 7 cenas, soma das falas entre 106 e 157 palavras;
- 1a frase das duas primeiras cenas com <=10 palavras, sem cenario/moldura
  (`abertura._PREFIXOS_CENARIO`);
- `gancho_proximo` e literalmente a ultima frase falada (o proximo episodio
  abre nela);
- `abre_do_anterior` repete os tokens do gancho anterior e a 1a fala o cobre;
- `loop_fim_inicio` tem tokens na 1a frase e na ultima frase (com ` / `, cada
  lado numa ponta, em qualquer ordem);
- `reviravolta` e um trecho da ultima cena, com tokens que nao aparecem na 1a;
- 2 descricoes de imagem por cena, com enquadramento e objeto proprios;
- `rehook` (OIT-75): a frase da cena 3 ou 4 que contradiz a primeira suspeita,
  e `ponte` no arquivo autorado: como a ultima fala emenda na cena 1 (sai no
  roteiro como `loop_bridge`, ao lado do `loop_fim_inicio` medido);
- `paleta_temporada` (OIT-80): a paleta fixa da temporada em todo episodio;
- `escolhas_criativas` sempre presente (persona unica, tipo de gancho que nao
  repete o vizinho, `cta` None);
- nenhuma frase de robo, nenhum ano explicito, nenhuma temporada resolvida.

`gancho_proximo` e `id` sao derivados no builder (`roteiro`), para nao haver
divergencia entre o campo e o texto.
"""
from __future__ import annotations

import re
from dataclasses import replace

from .contrato import EN_FOLCLORE
from .temporada import PALETA_TEMPORADA_PADRAO

# A persona e uma so para a temporada inteira: o mesmo caminhoneiro, 1a pessoa,
# cabine a noite, gravador ligado. `juizes_llm` importa este id (fonte unica).
PERSONA_NARRADOR = {
    "id": "caminhoneiro-das-fitas",
    "quem": "truck driver, first person, night cab, cassette recorder",
    "opiniao": "does not trust a road that already knows his name",
    "memoria": "his own voice showed up on a tape he never recorded",
    "tique": "keeps the recorder running even when he wants it off",
}

# Tipo de gancho por episodio: o modulo 7 garante que vizinhos nunca repetem.
TIPOS_GANCHO = ("threat", "question", "object", "voice", "rule", "name", "count")

EPISODIOS = {
    16: {
        "titulo": "The Rule at the Fallen Tree",
        "tela": "THE VINE KNOT TIGHTENS",
        "objeto": "vine",
        "chave": "footprints",
        "regra": "never look for the end of the knot",
        "abre": "Under the gravedigger's voice, something was whistling.",
        "loop": "the vine",
        "fio": "the vine knot on the trail",
        "reviravolta": "His bootlaces were green, and the truck was gone.",
        "rehook": "The third rule was not a warning: it was the instruction the trail had been waiting for me to follow.",
        "ponte": "The bootlaces and the footprints at the end point back to the vine where the whistling starts, so the last line hands the replay to the first.",
        "cenas": [
            "The vine waits where the whistling started. Under the gravedigger's "
            "voice, something was whistling. The guide heard it too and gave me "
            "rules.",
            "Rule one: carry tobacco in your left pocket. Rule two: never hunt in "
            "the hollow, not even a rat.",
            "The third rule is the hard one. Pass the same fallen tree twice, tie "
            "a vine knot and do not look for its end.",
            "Three fallen trees, and one looked new. The trail bent left, then back "
            "to the same trunk. I looked for the end of the knot.",
            "The knot got warm against my wrist. Something walked behind me, soft "
            "as bare feet.",
            "From uphill, the guide called my name in the gravedigger's voice. His "
            "lantern was below me, at the truck.",
            "At the bottom the truck was gone. I found his bootlaces in the mud, "
            "green and wet. The footprints still face the vine.",
        ],
        "imagens": [
            ["low angle on a green vine knot tied to a trail marker, one flashlight "
             "beam",
             "wide of a muddy trailhead at night, a single truck under the trees"],
            ["close of a plug of tobacco pressed into a palm, calloused fingers",
             "side view of a hiking guide holding up two fingers, lantern under his "
             "chin"],
            ["macro of a fallen tree trunk split across the trail, moss in the crack",
             "insert of a vine being knotted around a wrist, sap on the skin"],
            ["wide of the same split trunk seen from the other side, mud tracks",
             "detail of boot prints pointing back down the trail"],
            ["top-down of a wrist with a tight green knot, skin pale around it",
             "reverse angle of the empty trail behind, leaves flattened in a line"],
            ["medium of a lantern glowing downhill between trees, far below eye "
             "level",
             "close of the narrator's ear, breath visible, listening uphill"],
            ["wide of an empty pull-off at the bottom, tire marks and nothing else",
             "final close of green bootlaces half sunk in wet mud"],
        ],
    },
    17: {
        "titulo": "The Song Under the Hull",
        "tela": "IT KNEW HER NAME",
        "objeto": "diary",
        "chave": "song",
        "regra": "never sleep on the deck",
        "abre": "The footprints still face the vine.",
        "loop": "the vine",
        "fio": "the song under the hull",
        "reviravolta": "The song came back with a name I never gave it.",
        "rehook": "The fifth voice was not under the hull; it was the one I had been whistling along with all night.",
        "ponte": "The last line returns to the tied vine and the waiting song, the same vine the first line finds on deck, so a replay begins where the tape stops.",
        "cenas": [
            "The footprints still face the vine tonight. The biologist left her "
            "diary open on the chart table, and the pages are wet. I read the "
            "last entry twice.",
            "Nobody sleeps below deck on this boat. The crewman says a woman "
            "sings under the hull, and he moved his hammock to hear her better.",
            "I counted four of us at dusk and five voices after dark. The extra "
            "one came from under the waterline.",
            "Her handwriting gets steadier near the end. She wrote the same "
            "three notes I whistle when the road is empty.",
            "I asked the boatman what the song was called. He said nobody names "
            "it twice.",
            "At two in the morning the singing stopped and the hull went cold.",
            "The song came back with a name I never gave it. The vine is still "
            "tied, and the song waits.",
        ],
        "imagens": [
            ["extreme close-up of a wet diary page on a chart table, ink bleeding "
             "at the edge, one lamp above",
             "wide of an empty river boat deck under a low moon, a single "
             "hammock swinging"],
            ["low angle from the waterline up to a lit cabin window, black river",
             "medium shot of a crewman dragging a hammock across worn deck "
             "planks, face half in shadow"],
            ["overhead of four silhouettes on the bow and a fifth shadow in the "
             "water",
             "insert of a depth gauge needle trembling against the glass"],
            ["macro of handwriting growing larger across damp paper, page curling",
             "POV of two hands on a boat rail, fog swallowing the bow light"],
            ["two-shot at the stern, the narrator and the boatman lit by one "
             "lantern",
             "insert of a fuel-stained map with a single bend circled in pencil"],
            ["wide of the boat dead in black water, no wake, no lights",
             "close on hull planking with a palm pressed flat against it"],
            ["medium close of the narrator's face lit only by the instrument "
             "panel, rain on the glass",
             "final wide of the boat drifting into fog, one rope still tied to "
             "the rail"],
        ],
    },
    18: {
        "titulo": "Scales in the Ash",
        "tela": "THE OLD NAME IS HIS",
        "objeto": "receipt",
        "chave": "light",
        "regra": "never follow the light into the trees",
        "abre": "The vine is still tied.",
        "loop": "the light",
        "fio": "the old name on the radio",
        "reviravolta": "Arlindo used that name on the radio first.",
        "rehook": "The light was not following the river; it was tracing the old name the fisherman refused to say.",
        "ponte": "The light that ends the tape is already on the water in the opening shot, so the replay reads as one continuous night.",
        "cenas": [
            "Light on the water, and the vine is still tied. The old fisherman "
            "on the mangrove path pretends not to see it. He says the light came "
            "before the town was built.",
            "I ask about the burning line over the water. He draws it in the sand.",
            "The light moves like a snake that swallowed a lamp. It crosses the "
            "mangrove unbroken.",
            "The fisherman calls it a name older than the church. He will not say "
            "it twice.",
            "Zé Arlindo used that name on the radio on the Pampa road. I heard it "
            "through the static and wrote it on a fuel receipt.",
            "It comes down the sand tonight.",
            "Arlindo used that name on the radio first. The light still points to "
            "the road where Arlindo drives.",
        ],
        "imagens": [
            ["wide of a mangrove channel at night, a rope of light under the "
             "surface",
             "close-up of an old fisherman's hand pointing at the water, "
             "firelight on his knuckles"],
            ["overhead of a line drawn in wet sand with one finger",
             "medium shot of the fisherman's face turned away from the water"],
            ["low angle of a burning snake-shape crossing between roots, no "
             "smoke",
             "detail of mangrove branches unbent around a bright gap"],
            ["close of a church wall behind mangrove leaves, whitewash peeling",
             "two-shot in profile, the fisherman talking and the narrator "
             "writing on a receipt"],
            ["insert of a dashboard radio with a hand-printed name on the dial",
             "night highway seen through a bug-spattered windshield, static on "
             "the dash light"],
            ["wide of the sandbar with the light coming ashore",
             "close of wet sand grains lit from below"],
            ["POV over the steering wheel of a parked truck, headlights on an "
             "empty road",
             "final wide of a light line following the shoulder of the highway"],
        ],
    },
    19: {
        "titulo": "A Voice in the Static",
        "tela": "THE CAB IS EMPTY",
        "objeto": "radio",
        "chave": "static",
        "regra": "never leave the cab",
        "abre": "Arlindo drives ahead with his light still.",
        "loop": "the radio",
        "fio": "Arlindo's open channel",
        "reviravolta": "His cab keeps transmitting with nobody in it.",
        "rehook": "The static was not interference: his engine had been off since before he called me.",
        "ponte": "The dead radio at the end is the same radio that opens the tape on the mirror, so the loop closes on the transmitter.",
        "cenas": [
            "Arlindo drives ahead, his radio still on my mirror. We are "
            "hauling logs north and the radio is the only company. He calls me "
            "at midnight and his voice is wrong.",
            "Something is standing in the road, tall as a stump. He says it "
            "smells like wet fur.",
            "I tell him to stay in the cab and keep the engine running. The "
            "static cuts him off.",
            "I count the seconds between his calls.",
            "Then I hear his door handle.",
            "A roar comes through the speaker, and the smell reaches my cab.",
            "I call his name for an hour and his cab keeps transmitting. His radio "
            "still keeps transmitting, and nobody is breathing.",
        ],
        "imagens": [
            ["wide of two logging trucks on a black highway, one headlight pair "
             "in the mirror",
             "close-up of a CB radio handset on a worn seat, red channel light"],
            ["low angle from the bumper of something tall and dark at the edge of "
             "the headlights",
             "detail of a torn bark strip at chest height, mist"],
            ["medium of the narrator's hand on the gear shift, eyes on the "
             "mirror",
             "insert of the radio speaker grille, dust vibrating"],
            ["close of a dashboard clock, second hand reflected in the windshield",
             "wide of the empty road, one truck stopped far ahead"],
            ["extreme close of a door handle opening in the dark, no hand visible",
             "POV through the windshield, fog rolling across the center line"],
            ["low angle inside the cab, the narrator recoiling from the speaker",
             "detail of a paper air freshener swinging in a still cab"],
            ["wide of the idling truck with both doors closed, headlights on "
             "nothing",
             "final close of the radio meter lit and steady, seat empty"],
        ],
    },
    20: {
        "titulo": "Never Sleep on Your Back",
        "tela": "THE LAUGH IS INSIDE",
        "objeto": "scissors",
        "chave": "roof",
        "regra": "never sleep on your back",
        "abre": "His radio still carries his breathing, and nobody answers.",
        "loop": "the radio",
        "fio": "the rules of the farmhouse",
        "reviravolta": "The scissors are gone, and the laughter is inside the cab.",
        "rehook": "The scissors were meant to stay open; I was the one who closed them.",
        "ponte": "The laughter ends on the radio that opens the chapter, so the last line drops the viewer back into the first.",
        "cenas": [
            "The radio still carries his breathing, and nobody answers. I park at my "
            "grandmother's farm and the radio will not close. Her rules are taped "
            "above the sink in her careful hand.",
            "Dona Benedita helped her write them, years ago. The first rule is "
            "simple: never sleep on your back after supper.",
            "The second is a pair of scissors under the pillow, always open. The "
            "third says never answer the laugh on the roof.",
            "I sleep on my side and keep the scissors closed in my fist.",
            "At three the roof tiles click like long nails, and I do not answer.",
            "The laugh moves from the roof to the yard to the gravel.",
            "When I wake, the scissors are gone and the laugh is inside the cab. "
            "The scissors are still gone, and the laughter sits on the radio.",
        ],
        "imagens": [
            ["wide of a farmhouse yard at night, one truck parked with the radio "
             "light on",
             "close-up of taped handwritten rules above a chipped sink"],
            ["two-shot of the narrator and an old woman at a kitchen table, one "
             "lamp",
             "insert of a pair of open scissors lying on a pillow"],
            ["detail of roof tiles seen from below, a loose tile lifted",
             "medium of the narrator lying on his side, fist closed on the sheet"],
            ["overhead of a narrow bed, a body curled away from the ceiling",
             "close of fingertips white around the scissor handle"],
            ["low angle of a dark ceiling with a single crack, long shadows",
             "wide of the yard gravel lit by one window"],
            ["POV from the bed toward the open door, truck cab visible outside",
             "detail of the truck door handle with a wet print on it"],
            ["wide of the cab interior in the morning, seat empty, radio on",
             "final close of an empty pillow with a dent the size of a fist"],
        ],
    },
    21: {
        "titulo": "The Teeth in the Notebook",
        "tela": "THE GATE OPENED INWARD",
        "objeto": "notebook",
        "chave": "bite",
        "regra": "never open the corral at night",
        "abre": "Laughter follows me, and the scissors are still gone.",
        "loop": "the laughter",
        "fio": "the left hand of the neighbor",
        "reviravolta": "The chain is on the inside, and the gate opens inward.",
        "rehook": "The neighbor was not keeping the gate shut; he was keeping it from opening inward.",
        "ponte": "The laughter shut inside the gate at the end is the laughter that opens the tape, so the replay starts at the same sound.",
        "cenas": [
            "Laughter follows me, and the scissors are still gone. In the Seridó I "
            "read a vet's notebook by the dome light. Goats die on Friday "
            "mornings with one clean bite.",
            "The vet writes down every wound and every owner. One neighbor is "
            "pale and has a fresh cut on his left hand.",
            "The neighbor works the corral gate with his right hand only. I check "
            "the hinges and the gate opens inward.",
            "The notebook says the bites stopped when the gate was chained. The "
            "chain is still there, and it was not broken.",
            "On Friday the goats are clean and the corral is empty.",
            "The vet's last page is a map of the farm with one line through it.",
            "The chain is on the inside, and the vet stops writing. The gate is "
            "still open inward, and the laughter is inside.",
        ],
        "imagens": [
            ["close of a spiral notebook under a dome light, handwriting at an "
             "angle",
             "wide of a thorn corral at first light, goats far from the fence"],
            ["medium of a pale man's hands on a fence rail, one wrapped in cloth",
             "insert of a fresh cut photographed in the notebook margin"],
            ["low angle of gate hinges rusted and clean in the wrong places",
             "detail of a chain hanging slack on the inside post"],
            ["wide of an empty corral with the gate standing open",
             "close of boot prints crossing the gate line twice"],
            ["overhead of a map page with a single pencil line through the yard",
             "medium of the vet's chair empty beside a cluttered desk"],
            ["detail of a chain end bolted to the inner post",
             "medium of the vet's pen lifted off the page, lamp still on"],
            ["wide of the farm from the road, gate standing open inward",
             "final close of the chain on the inner post, padlock untouched"],
        ],
    },
    22: {
        "titulo": "The Man in the Bow",
        "tela": "HE IS ALREADY THERE",
        "objeto": "oar",
        "chave": "ferry",
        "regra": "never cross after dark",
        "abre": "The gate is still open inward.",
        "loop": "the gate",
        "fio": "the dry oar",
        "reviravolta": "In the mirror the passenger is already on the bank we left.",
        "rehook": "The passenger did not fall from the bow; he stepped off it, and the water held him.",
        "ponte": "The passenger waiting at the gate in the last line is the gate the ferryman refuses to name in the first.",
        "cenas": [
            "The ferryman says the gate is still open inward. He will not take "
            "the boat out after dark, not for money. I ask what happened the last "
            "time he did.",
            "A passenger paid him to cross at midnight. The man carried a paper "
            "bag and did not speak.",
            "Halfway across, the engine died and the oar would not stay in the "
            "water. The passenger laughed once and stepped off the bow.",
            "The ferryman rowed back and did not look behind him.",
            "In the morning the paper bag was on the sand, dry. Nothing inside "
            "it, and no footprints on the bank.",
            "He has not crossed after dark since that night.",
            "In the mirror the passenger is already on the bank we left. The oar "
            "is still dry, and the passenger waits at the gate.",
        ],
        "imagens": [
            ["wide of a river ferry tied to a wooden landing at dusk",
             "close of a chain padlock on the landing gate, key still in it"],
            ["medium of a man in a grey coat stepping onto the bow, paper bag "
             "under one arm",
             "detail of a bank note folded on the ferryman's palm"],
            ["low angle of a dry oar lying across wet deck boards",
             "wide of the boat mid-river, engine hatch open, one figure at the "
             "rail"],
            ["POV over the ferryman's shoulder rowing away, wake widening",
             "close of hands on the oars, knuckles pale"],
            ["overhead of a paper bag on sand at dawn, no footprints around it",
             "detail of a bank of wet mud with no marks"],
            ["wide of the landing empty, boat covered for the night",
             "medium of the ferryman refusing with one hand raised"],
            ["close of a truck wing mirror reflecting a riverbank",
             "final wide of the far bank at night, one small figure waving"],
        ],
    },
    23: {
        "titulo": "The White Hat",
        "tela": "THERE IS NO HEAD",
        "objeto": "glass",
        "chave": "hat",
        "regra": "never serve the man in white",
        "abre": "The passenger waits, and the oar is still dry.",
        "loop": "the passenger",
        "fio": "the third glass",
        "reviravolta": "Under the hat there is no head, only a wet ring.",
        "rehook": "The river was not rising with the tide; it rose each time I poured him another glass.",
        "ponte": "The full third glass at the end is the drink he orders in the first line, so the replay starts mid-pour.",
        "cenas": [
            "The passenger waits, and the oar is still dry. He sits at my bar in "
            "Santarém with a white hat and orders the same drink. I pour, and the "
            "river is already at the door.",
            "He never takes off the hat and never pays. The third time, the water "
            "reaches the second table.",
            "The girl behind the counter stops wiping glasses and goes home.",
            "I serve him again, and the river climbs another step.",
            "When he finally leaves, the water goes with him.",
            "The hat stays on the counter, and the river drops to the "
            "floorboards.",
            "Under the hat there is no head, only a wet ring on the wood. The "
            "third glass is still full, and the passenger is gone.",
        ],
        "imagens": [
            ["wide of a riverside bar doorway with water at the threshold",
             "medium of a stranger in a white hat at the end of the counter"],
            ["close of a white hat brim and a shadow that does not match the lamp",
             "detail of river water curling around a table leg"],
            ["overhead of a counter wiped clean, rag left behind",
             "wide of an empty bar, chairs pushed back, door open on the river"],
            ["close of a refilled glass, no reflection of a face in it",
             "low angle of water climbing one more step"],
            ["wide of the doorway at midnight, river level falling",
             "detail of wet floorboards drying in a line toward the door"],
            ["medium of a white hat on the counter under one lamp",
             "close of a wet ring spreading under the hat"],
            ["top-down of the hat brim, empty floor inside it",
             "final close of a full third glass and a hat with no one under it"],
        ],
    },
    24: {
        "titulo": "The Bottle She Kept",
        "tela": "SHE ASKED ME TO CARRY IT",
        "objeto": "bottle",
        "chave": "cork",
        "regra": "never open the bottle",
        "abre": "Her table still holds the third glass, full.",
        "loop": "the glass",
        "fio": "the bottle in the cab",
        "reviravolta": "She never told me the fourth rule.",
        "rehook": "The fourth rule was not a warning she forgot; she handed it to me with the bottle.",
        "ponte": "The breathing bottle in the cab at the end is the bottle under her floor, and the glass in the cab is the glass on her table in the first line.",
        "cenas": [
            "Her table still holds the third glass, full. Dona Benedita lives "
            "behind the church in Taubaté and keeps the shutters closed. She "
            "knows what I carry before I open my bag.",
            "She gives three rules for the bottle under her floor. Never open "
            "it, never answer it, and never say come tomorrow.",
            "The cork moves while she talks, like a small lung. She says she "
            "broke the fourth rule herself, years ago.",
            "I ask which one, and she puts the bottle in my bag.",
            "She says the cork breathes in time with my recorder light. I check, "
            "and it does.",
            "On the road the bottle clicks against the jack with every bump.",
            "She never told me the fourth rule, and she is still standing in the "
            "yard. The bottle is still breathing beside the glass in the cab.",
        ],
        "imagens": [
            ["medium of an old woman at a kitchen table, shutters closed, one "
             "candle",
             "insert of a third glass set on a lace cloth, untouched"],
            ["low angle of a floorboard lifted, a dark bottle neck showing",
             "close of a cork with a thumb resting on top of it"],
            ["macro of the cork moving in the neck of the bottle",
             "detail of an old woman's face lit from below by the candle"],
            ["two-shot of the bottle passing between two hands over the table",
             "wide of a canvas bag on the floor, bottle shape inside"],
            ["close of a recorder LED blinking beside the bottle",
             "insert of the cork rising once and settling"],
            ["wide of a truck cab at night, bottle standing on the seat",
             "low angle of the bottle clicking against a tire jack"],
            ["medium of the old woman standing in the yard in the dark",
             "final close of the bottle on the passenger seat, cork moving"],
        ],
    },
    25: {
        "titulo": "The Stones That Burned",
        "tela": "THE WEDDING WAS THURSDAY",
        "objeto": "notebook",
        "chave": "hoof",
        "regra": "never look at the gallop",
        "abre": "The bottle keeps breathing beside me.",
        "loop": "the bottle",
        "fio": "the parish book and the missing signature",
        "reviravolta": "The wedding was on a Thursday, not a Friday.",
        "rehook": "The church was not locked to keep something out; it was locked to keep the wedding in.",
        "ponte": "The bottle that never leaves at the end is the bottle breathing beside him in the opening line, so the replay never breaks the road.",
        "cenas": [
            "Beside me on the road, the bottle never stops breathing. The "
            "sacristan in Pirenópolis sells me the notebook for a favor. He "
            "wants me to leave before the guests arrive.",
            "The notebook describes hoofprints burned into the churchyard "
            "stones. The priest left town and never came back.",
            "The doors were locked from inside.",
            "After midnight the stones smoked and the guests stayed inside.",
            "The last page is a name that shakes. It is not the priest's hand.",
            "The guests left before dawn and nobody signed the register.",
            "I check the parish book: the wedding was on a Thursday. The name is "
            "still there, and the bottle never left.",
        ],
        "imagens": [
            ["wide of a colonial churchyard at night, cobbles reflecting "
             "lamplight",
             "medium of a sacristan handing over a notebook through a door gap"],
            ["overhead of hoofprints scorched into stone, ash in the grooves",
             "close of a notebook page with the same marks drawn in pencil"],
            ["low angle of church doors barred from the inside",
             "detail of a wedding ribbon tied to a railing, faded"],
            ["wide of empty pews and one open door, smoke low on the floor",
             "close of a stone step, heat cracks in the surface"],
            ["macro of shaky handwriting on the last page",
             "insert of a signature line left blank"],
            ["overhead of a parish register open on a table",
             "detail of a date column with one entry rewritten"],
            ["two-shot of the narrator and the parish book under a desk lamp",
             "final close of a name in pencil above an empty signature line"],
        ],
    },
    26: {
        "titulo": "One More File",
        "tela": "THE FILE IS HIM",
        "objeto": "file",
        "chave": "radio",
        "regra": "never stop for a man who does not blink",
        "abre": "The name was never written, and it is still there.",
        "loop": "the name",
        "fio": "the old file on the dispatcher",
        "reviravolta": "The file describes the dispatcher.",
        "rehook": "The file was not about a missing driver; it was about the one reading it to me.",
        "ponte": "The name nobody says on the open channel at the end is the name the first line says was never written.",
        "cenas": [
            "The name was never written, and it is still there. He wants the mile "
            "marker and the color of the man's coat. I give him both and the line "
            "goes quiet.",
            "A dry man stands in my headlights, arms down. He does not blink "
            "and does not move when I honk.",
            "The dispatcher reads an old file while I keep the engine running.",
            "The file describes a driver, a route, and a night exactly like this "
            "one.",
            "He reads the plate number out loud, and it is my plate.",
            "I ask who wrote the file. The line clicks.",
            "The file describes the dispatcher, and the dry man holds a radio. "
            "The channel is still open, and nobody is saying the name.",
        ],
        "imagens": [
            ["medium of a truck cab at night, radio handset off the hook",
             "close of a mile marker post barely lit by headlights"],
            ["low angle of a grey figure standing in the beam, arms straight down",
             "detail of dry cracked skin on a hand at the edge of the light"],
            ["overhead of a dispatch desk with a paper file open under a lamp",
             "insert of a rubber stamp and an ink pad"],
            ["close of a typewritten page describing a highway at night",
             "wide of an empty office with one chair pulled out"],
            ["macro of a license plate number in a photograph on the file",
             "insert of the same plate on the narrator's truck"],
            ["medium of the narrator holding the handset, eyes on the file",
             "detail of a radio light going from green to red"],
            ["two-shot of the dispatcher's photo clipped to the file",
             "final wide of the dry man holding a radio in the headlights"],
        ],
    },
    27: {
        "titulo": "What I Actually Recorded",
        "tela": "SOMEONE WAS COUNTING",
        "objeto": "camera",
        "chave": "steps",
        "regra": "never claim you proved it",
        "abre": "The channel is open, and nobody says the name.",
        "loop": "the channel",
        "fio": "the counting inside the tent",
        "reviravolta": "It was someone counting my steps, slowly, from inside the tent.",
        "rehook": "The thing I came to prove was not outside the tent; it was counting from inside it.",
        "ponte": "The recording counting steps at the end is already running on the open channel of the first line, so the replay keeps counting.",
        "cenas": [
            "The channel is open, and nobody says the name. I came to "
            "the Madeira to prove a ground sloth still walks. The guide laughed "
            "and lent me a camera.",
            "We found broken saplings and a smell like wet rot. The guide stopped "
            "talking after the second night.",
            "On the last night I set the recorder on the tent floor.",
            "What I heard was not a roar. It was someone counting my steps, "
            "slowly, from inside the tent.",
            "The counting stopped when I stopped, and started again when I moved.",
            "The guide was asleep in the other hammock with his mouth open.",
            "I played it back at dawn and the voice was counting from inside the "
            "tent. The recording still counts my steps on the channel.",
        ],
        "imagens": [
            ["wide of a river camp at night, one tent and a boat pulled up",
             "medium of a guide laughing with a camera held out"],
            ["low angle of snapped saplings at knee height, sap on the breaks",
             "detail of a boot print filling with black water"],
            ["close of a small recorder set on a tent floor beside a boot",
             "overhead of a canvas tent lit from inside by one lamp"],
            ["macro of the recorder speaker grille, dust on the mesh",
             "wide of the tent wall, a shadow pressed against it"],
            ["POV from a hammock toward the tent flap, dark outside",
             "detail of a hammock rope tightening"],
            ["medium of the guide asleep, mouth open, one arm off the hammock",
             "close of dew on the camera lens at dawn"],
            ["two-shot of the narrator and the guide listening to the recorder",
             "final close of the recorder counter stopped at an odd number"],
        ],
    },
    28: {
        "titulo": "Coffee by the Window",
        "tela": "IT FINISHED MY SENTENCE",
        "objeto": "recorder",
        "chave": "whistle",
        "regra": "never say come tomorrow",
        "abre": "The recording still counts my steps.",
        "loop": "the whistle",
        "fio": "the whistle in the cab",
        "reviravolta": "The recorder shows eleven minutes I did not record.",
        "rehook": "The whistle did not come from outside the glass; it came from the empty seat beside me.",
        "ponte": "The whistle that stays in the cab at the end is already beside the recording in the opening line.",
        "cenas": [
            "The recording still counts my steps beside the whistle. In Abaetetuba "
            "the sound starts coming from the machine itself. I write down four "
            "rules and tape them to the dashboard.",
            "Rule one: coffee and tobacco by the window. Rule two: never whistle "
            "back, not even once.",
            "Rule three: never say come tomorrow to anything outside the glass. "
            "Rule four: keep the engine running until the sun is up.",
            "On the third night the sound comes from the empty passenger seat.",
            "I say come tomorrow, and the whistle finishes the sentence. The "
            "words leave my mouth and keep going after I stop.",
            "I turn the engine off and something stays in the cab.",
            "I do not sleep, and the recorder shows eleven minutes I did not "
            "record. The whistle still stays in the cab with the engine off.",
        ],
        "imagens": [
            ["close of a hand-printed rule list taped to a truck dashboard",
             "wide of a riverside house at dawn, window open, coffee steaming"],
            ["detail of a cup and a plug of tobacco on a windowsill",
             "low angle of a small recorder on a table, red light on"],
            ["overhead of four numbered rules written in block letters",
             "medium of the narrator's hand hovering over the ignition key"],
            ["wide of the cab at night, empty passenger seat lit by the dash",
             "close of a seat belt buckle moving on its own"],
            ["two-shot of the narrator's mouth mid-word and the recorder beside "
             "him",
             "detail of a sound wave drawn on a notepad, one line longer"],
            ["low angle of the ignition key turned off, dashboard dark",
             "wide of the cab from outside, one small light still on"],
            ["overhead of a recorder display showing a long recording",
             "final close of the empty passenger seat, window fogged from "
             "inside"],
        ],
    },
    29: {
        "titulo": "The Knot and the Elder",
        "tela": "WHICH RULE DID YOU BREAK",
        "objeto": "vine",
        "chave": "footprints",
        "regra": "never hunt in the hollow",
        "abre": "The whistle still stays in the cab.",
        "loop": "the radio",
        "fio": "the question about the broken rule",
        "reviravolta": "The rule I broke was looking for the end of the vine.",
        "rehook": "The guardian was not following me; I was following the end it guards.",
        "ponte": "The open radio at the end is the radio that answers in the first line, so the elder's question opens the replay.",
        "cenas": [
            "The whistle still stays, and the radio answers. The elder waits "
            "in the clearing with two stools and no fire. He asks me to name the "
            "first thing I did wrong.",
            "I tell him about the vine and the footprints. He nods as if he "
            "already knew the shape of it.",
            "He says the guardian only follows people who look for the end.",
            "I ask what the next rule is, and he shakes his head.",
            "He says I will learn it from the one who whistles.",
            "The elder gives me a knot of green vine and tells me not to untie "
            "it.",
            "He says the rule I broke was looking for the end of the vine. He "
            "asks for the vine, and the radio is still open.",
        ],
        "imagens": [
            ["wide of a forest clearing with two wooden stools and no fire",
             "medium of an elder seated with his hands on his knees"],
            ["close of a vine knot held between two fingers",
             "low angle of footprints in soft ground facing the wrong way"],
            ["medium of the elder's face, eyes on the narrator",
             "detail of the narrator's hands resting open on his knees"],
            ["two-shot across the stools, the elder shaking his head",
             "wide of the trail behind them, leaves undisturbed"],
            ["close of the elder's mouth, one hand raised to the trees",
             "insert of the truck cab visible through the trees, window open"],
            ["macro of green vine being knotted, sap on the fingers",
             "wide of the clearing from above, two figures small"],
            ["medium of the narrator holding the knot, listening",
             "final close of the dashboard radio lit in the parked truck"],
        ],
    },
    30: {
        "titulo": "The Last Tape",
        "tela": "IT IS MY OWN VOICE",
        "objeto": "recorder",
        "chave": "light",
        "regra": "never stop the car",
        "abre": "The radio is still open, and the vine is gone.",
        "loop": "the radio",
        "fio": "the light keeping pace",
        "reviravolta": "The last tape plays my own voice.",
        "rehook": "The light in the grass was not following the car; it was reading the mile numbers with me.",
        "ponte": "The radio stays open at the end exactly as it is open in the first line, and the light keeps pace, so the replay rolls without a cut.",
        "cenas": [
            "The vine is gone, and the radio is still open. On the Pampa highway "
            "the channel finds Zé Arlindo again. He reads the mile numbers like a "
            "man saying goodbye.",
            "I answer him and he keeps reading numbers. Then the tape hisses and "
            "his voice stops mid-number.",
            "I drive with the windows down and the grass moving too fast.",
            "A light comes level with the mirror and stays there.",
            "I turn the recorder off and it keeps running.",
            "The wipers start on a dry windshield and will not stop.",
            "The last tape plays my own voice reading the same mile numbers, and "
            "the light in the grass keeps pace. The radio stays open, and the "
            "light in the grass keeps pace with the car.",
        ],
        "imagens": [
            ["wide of an empty highway at night, one car with headlights low",
             "close of a dashboard radio tuned to a channel with no station"],
            ["medium of the narrator driving, window down, hair moving",
             "insert of a cassette tape turning in a deck"],
            ["low angle of tall grass at the roadside blurred by speed",
             "wide of the car from the side, a faint glow following"],
            ["close of a wing mirror filled with a soft light",
             "POV over the steering wheel, a light line running level with the "
             "car"],
            ["detail of a recorder switch flipped to off, red light still on",
             "medium of the narrator's hand loose on the wheel"],
            ["close of windshield wipers moving across dry glass",
             "wide of the hood from above, dust lifting"],
            ["two-shot of the speedometer and the mirror, light steady behind",
             "final wide of the car small on the dark highway, one light in the "
             "grass keeping pace"],
        ],
    },
}


def _frases(texto: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", str(texto or "")) if s.strip()]


# Contrato do corpus autorado: v2.3 congelado (61-95 s, 106-157 palavras).
# Derivado do perfil EN vigente para nao repetir o resto da tabela; os numeros que
# mudaram no v2.4 ficam declarados AQUI, uma vez, porque o texto publicado de
# E16-E20 nao muda. Quem le roteiro novo usa `contrato.EN_FOLCLORE`.
CONTRATO_DO_CORPUS = replace(EN_FOLCLORE, palavras=(106, 157), palavras_alvo=127,
                             duracao_s=(61.0, 95.0), duracao_alvo_s=75.0,
                             tomadas=(12, 22))


def episodio_autorado(numero: int) -> dict:
    """Ficha autorada do episodio (ValueError se o numero nao tem roteiro)."""
    try:
        return EPISODIOS[int(numero)]
    except KeyError as exc:
        raise ValueError(f"sem roteiro autorado para o E{numero}") from exc


def _escolhas_criativas(numero: int, base: dict) -> dict:
    """Escolhas criativas do episodio: as autoradas ou uma unica por numero.

    O dict e obrigatorio (`juizes_llm.checar_escolhas_criativas`): sem ele o
    episodio nao prova que decidiu ritmo, detalhe, persona, plano visual e tipo
    de gancho. Nada aqui muda as falas.
    """
    existente = base.get("escolhas_criativas")
    if isinstance(existente, dict) and existente:
        return dict(existente)
    tipo = TIPOS_GANCHO[(int(numero) - 16) % len(TIPOS_GANCHO)]
    objeto = str(base.get("objeto") or "objeto")
    chave = str(base.get("chave") or "chave")
    return {
        "ritmo": ("short sentence, long sentence, one held pause before the last "
                  "line"),
        "detalhe_imperfeito": f"the {objeto} keeps a fold around the {chave}",
        "persona": PERSONA_NARRADOR["id"],
        "decisao_visual": (f"E{int(numero)}: two shots on the {chave}, one insert "
                           f"on the {objeto}, no face"),
        "tipo_gancho": tipo,
        "cta": None,
        "opiniao": PERSONA_NARRADOR["opiniao"],
        "memoria": PERSONA_NARRADOR["memoria"],
    }


def roteiro(numero: int, ficha: dict) -> dict:
    """Roteiro completo do episodio, com `gancho_proximo` derivado da ultima frase."""
    base = episodio_autorado(numero)
    if len(base["imagens"]) != len(base["cenas"]):
        raise ValueError(f"E{numero}: cenas e imagens fora de par")
    cenas = [{"fala": fala, "imagens": list(imagens)}
             for fala, imagens in zip(base["cenas"], base["imagens"], strict=True)]
    if not 6 <= len(cenas) <= 8:
        raise ValueError(f"E{numero}: {len(cenas)} cenas (esperado 6 a 8)")
    ultima = _frases(cenas[-1]["fala"])
    if not ultima:
        raise ValueError(f"E{numero}: ultima cena sem frase")
    return {
        "id": f"s01e{int(numero):02d}",
        "episodio": int(numero),
        "temporada": 1,
        "titulo": base["titulo"],
        "criatura": (ficha or {}).get("criatura"),
        "estrutura": (ficha or {}).get("estrutura"),
        "local": (ficha or {}).get("local"),
        "reviravolta": base["reviravolta"],
        "rehook": base["rehook"],
        "loop_fim_inicio": base["loop"],
        "loop_bridge": base["ponte"],
        "paleta_temporada": PALETA_TEMPORADA_PADRAO,
        "abre_do_anterior": base["abre"],
        "fio_que_avanca": base["fio"],
        "gancho_proximo": ultima[-1],
        "gancho_tela": {"texto": base["tela"]},
        "cenas": cenas,
        "metadados": {
            "titulo_post": f"{base['titulo']} | The Night Road Tapes "
                           f"S01E{int(numero):02d}",
            "regra_da_premissa": base["regra"],
        },
        "imagens_por_cena": 2,
        "escolhas_criativas": _escolhas_criativas(numero, base),
        "fonte": "fabrica_roteiros",
        "aprovado_jarvis": False,
        "objeto": base["objeto"],
        "chave": base["chave"],
    }
