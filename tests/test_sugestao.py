"""Sugestão de alvos pelo histórico + desafio."""
from datetime import date

import pytest

from gestao import sugestao
from gestao.models import Indicador, Meta, Pessoa, Resultado, db
from gestao.sugestao import alvo_desafiador, meses_base

from test_glpi import cliente  # noqa: F401  (fixture com GLPI falso: Ana solucionou 3 em março e 1 em abril)


def test_alvo_quantidade_mais_desafio():
    assert alvo_desafiador(100, 'un', 'maior') == 120          # exemplo: 100 chamados → 120
    assert alvo_desafiador(41.3, 'un', 'maior') == 50          # arredonda para cima
    assert alvo_desafiador(10, 'h', 'menor') == 8.0
    assert alvo_desafiador(None, 'un', 'maior') is None


def test_alvo_percentual_fecha_metade_do_caminho():
    assert alvo_desafiador(90, '%', 'maior') == 95.0           # SLA 90% → 95%
    assert alvo_desafiador(100, '%', 'maior') == 100.0
    assert alvo_desafiador(20, '%', 'menor') == 10.0           # backlog vencido 20% → 10%
    assert alvo_desafiador(80, '%', 'maior', fecha=25) == 85.0


def test_meses_base_atravessa_o_ano():
    assert meses_base(3, date(2027, 2, 10)) == [(2026, 11), (2026, 12), (2027, 1)]


def test_pagina_sugere_pelo_glpi_e_lancado(cliente, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sugestao, 'meses_base', lambda n, hoje=None: [(2026, 3), (2026, 4)])
    ids = cliente.app.ids
    with cliente.app.app_context():
        ind = Indicador(nome='Docs', unidade='un')
        meta = Meta(ano=2026, indicador=ind, pessoa_id=ids['bia'], alvo=1)
        db.session.add(meta)
        db.session.flush()
        db.session.add_all([Resultado(meta_id=meta.id, mes=3, realizado=10), Resultado(meta_id=meta.id, mes=4, realizado=20)])
        db.session.commit()
        ids['docs'] = meta.id
    html = cliente.get(f'/metas/sugerir?ano=2026&equipe={ids["eq"]}').get_data(as_text=True)
    assert f'name="alvo-{ids["meta"]}" value="3"' in html        # Ana, GLPI: média 2 → 2,4 → 3
    assert f'name="alvo-{ids["docs"]}" value="18"' in html       # Bia, lançado: média 15 → 18

    cliente.post('/metas/sugerir', data={'_csrf': cliente.token, 'ano': 2026, 'equipe': ids['eq'],
                                         'aplicar': [ids['docs']], f'alvo-{ids["docs"]}': '18'})
    with cliente.app.app_context():
        assert db.session.get(Meta, ids['docs']).alvo == 18
        assert db.session.get(Meta, ids['meta']).alvo == 3       # não marcada: não muda (já era 3)


def test_nova_meta_pelo_historico(cliente, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sugestao, 'meses_base', lambda n, hoje=None: [(2026, 3), (2026, 4)])
    ids = cliente.app.ids
    with cliente.app.app_context():
        ind = Indicador(nome='SLA', unidade='%', metrica_glpi='sla')
        db.session.add(ind)
        db.session.commit()
        ind_id = ind.id
    cliente.post('/metas/nova', data={'_csrf': cliente.token, 'ano': 2027, 'equipe': ids['eq'],
                                      'indicador_id': ind_id, 'destino': 'todos', 'alvo': '', 'pelo_historico': '1'})
    with cliente.app.app_context():
        metas = {m.pessoa_id: m.alvo for m in Meta.query.filter_by(ano=2027, indicador_id=ind_id)}
    # Ana: SLA mar 50%, abr 0% (1 fora do prazo) → média 25% → 25 + 75/2 = 62,5. Bia não tem vínculo → não criada.
    assert metas == {ids['ana']: pytest.approx(62.5)}
