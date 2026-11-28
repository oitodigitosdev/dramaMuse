"""Propriedades da agenda automatica.

Regras do canal: a agenda so liga com `DRAMAMUSE_AUTO_AGENDAR=1` explicito; o
slot escolhido e da lista do canal, esta no futuro (com a margem do Buffer) e
nunca esta ocupado, entao dois episodios nunca caem no mesmo horario.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest
from hypothesis import given, strategies as st

from dramamuse import auto_agendar, publicar

LIGADOS = {"1", "true", "sim", "yes", "on"}
HORARIOS = [time(8, 30), time(21, 0)]
FUSO = publicar.FUSO_PADRAO


@given(valor=st.one_of(
    st.none(),
    st.text(st.characters(blacklist_characters="\x00"), max_size=12)))
def test_ligado_so_com_valor_explicito(valor):
    """Ausente, vazia ou valor estranho desliga; so 1/true/sim/yes/on liga."""
    with pytest.MonkeyPatch.context() as mp:
        if valor is None:
            mp.delenv(auto_agendar.VARIAVEL, raising=False)
        else:
            mp.setenv(auto_agendar.VARIAVEL, valor)
        esperado = valor is not None and valor.strip().lower() in LIGADOS
        assert auto_agendar.ligado() is esperado


@given(dia=st.integers(-30, 30),
       hora=st.sampled_from(HORARIOS),
       deslocamento_min=st.integers(-30, 30),
       ocupados=st.lists(st.tuples(st.integers(-2, 3), st.sampled_from(HORARIOS)),
                         min_size=0, max_size=6))
def test_proximo_slot_livre_e_da_lista_esta_no_futuro_e_desocupado(
        dia, hora, deslocamento_min, ocupados):
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv(auto_agendar.VARIAVEL_SLOTS, "08:30,21:00")
        base = datetime.combine(
            datetime(2026, 11, 28, tzinfo=FUSO).date() + timedelta(days=dia),
            hora,
            tzinfo=FUSO,
        )
        agora = base + timedelta(minutes=deslocamento_min)
        marca = {datetime.combine(agora.date() + timedelta(days=deslocamento), horario,
                                  tzinfo=FUSO): ["ep"]
                 for deslocamento, horario in ocupados}
        escolhido = auto_agendar.proximo_slot_livre(
            out="/nao/existe", agora=agora, ocupados=marca)
        assert escolhido.time() in HORARIOS
        assert escolhido - agora >= publicar.MARGEM_PADRAO
        assert escolhido not in marca
        outro = auto_agendar.proximo_slot_livre(
            out="/nao/existe", agora=agora, ocupados={**marca, escolhido: ["novo"]})
        assert outro != escolhido


@given(itens=st.lists(st.sampled_from(["08:30", "21:00", "8:30", "24:00",
                                       "08:60", "abc", "", "07:05"]),
                      min_size=1, max_size=5))
def test_slots_aceita_so_hh_mm_e_devolve_ordenado_sem_repeticao(itens):
    bruto = ",".join(itens)
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv(auto_agendar.VARIAVEL_SLOTS, bruto)
        if not bruto.strip():
            assert auto_agendar.slots() == [time(8, 30), time(21, 0)]
            return
        validos = all(len(item) == 5 and item[2] == ":" and item[:2].isdigit()
                      and item[3:].isdigit() and 0 <= int(item[:2]) <= 23
                      and 0 <= int(item[3:]) <= 59 for item in itens)
        if not validos:
            with pytest.raises(auto_agendar.RecusaAgenda):
                auto_agendar.slots()
            return
        esperado = sorted({time(int(item[:2]), int(item[3:])) for item in itens})
        assert auto_agendar.slots() == esperado
