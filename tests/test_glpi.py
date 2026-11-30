"""Apuração GLPI: regras das métricas (puras) e a página, com uma fonte falsa no lugar do MySQL."""
import re
from datetime import datetime as dt

import pytest

from gestao import create_app
from gestao.glpi import sugerir_usuario
from gestao.glpi.apuracao import Chamado, DadosGLPI, Escopo, apurar, consolidar
from gestao.glpi.fonte import categoria_indevida
from gestao.models import Equipe, Indicador, Meta, Pessoa, Resultado, db

ANA, BIA, OUTRO = 10, 20, 99         # users_id no GLPI
N1, N2 = 1, 2                        # groups_id no GLPI


def ch(id_, autor=ANA, solucao=dt(2026, 3, 10), prazo=dt(2026, 3, 12), tipo=2, dur=3600,
       indevido=False, abertura=dt(2026, 3, 1), tecnicos=(ANA,), grupos=(N1,)):
    return Chamado(id=id_, titulo=f'c{id_}', tipo=tipo, abertura=abertura, solucao=solucao, prazo=prazo,
                   duracao_seg=dur, categoria='0 - Chamado Indevido > Duplicado' if indevido else '4 - Desktop',
                   indevido=indevido, autor_solucao=autor, tecnicos=frozenset(tecnicos),
                   grupos=frozenset(grupos))


SOLUCIONADOS = [
    ch(1),                                                   # Ana, no prazo
    ch(2, solucao=dt(2026, 3, 20), dur=7200),                # Ana, fora do prazo
    ch(3, prazo=None, tipo=1),                               # Ana, incidente, sem prazo
    ch(4, indevido=True),                                    # indevido: não conta
    ch(5, autor=BIA),                                        # Bia
    ch(6, autor=OUTRO),                                      # alguém não vinculado
    ch(7, solucao=dt(2026, 4, 2)),                           # abril
]
EM_ABERTO = [
    ch(20, solucao=None, prazo=dt(2026, 3, 15), abertura=dt(2026, 3, 2)),     # vencido no fim de março
    ch(21, solucao=None, prazo=dt(2026, 4, 30), abertura=dt(2026, 3, 2)),     # no prazo
    ch(22, solucao=dt(2026, 4, 5), prazo=dt(2026, 3, 20), abertura=dt(2026, 3, 5)),  # aberto em 31/03, vencido
    ch(23, solucao=None, prazo=dt(2026, 3, 1), abertura=dt(2026, 4, 3)),      # só abriu em abril
]
DADOS = DadosGLPI(SOLUCIONADOS, EM_ABERTO)
P_ANA = Escopo('pessoa', usuario=ANA)
EQ = Escopo('equipe', membros=frozenset({ANA, BIA}), grupos=frozenset({N1}))


def test_chamados_por_autor_da_solucao_sem_indevidos():
    assert apurar('chamados', DADOS, 2026, 3, P_ANA).valor == 3
    assert apurar('chamados', DADOS, 2026, 3, EQ).valor == 4           # Ana 3 + Bia 1 (o não vinculado fica fora)
    assert apurar('incidentes', DADOS, 2026, 3, P_ANA).valor == 1


def test_sla_ignora_chamados_sem_prazo():
    ap = apurar('sla', DADOS, 2026, 3, P_ANA)
    assert ap.valor == 50.0 and ap.destaque == {1}
    assert 'sem prazo' in ap.observacao


def test_taxa_de_indevidos():
    ap = apurar('indevidos', DADOS, 2026, 3, P_ANA)
    assert {c.id for c in ap.base} == {1, 2, 3, 4} and ap.destaque == {4} and ap.valor == 25.0
    assert apurar('indevidos', DADOS, 2026, 3, EQ).valor == 20.0       # 1 de 5 (Ana 4 + Bia 1)


def test_tempo_medio_em_horas():
    assert apurar('tempo_medio', DADOS, 2026, 3, P_ANA).valor == pytest.approx(1.3, abs=0.05)  # (1+2+1)/3


def test_backlog_vencido_no_fim_do_mes():
    ap = apurar('backlog_vencido', DADOS, 2026, 3, P_ANA)
    assert {c.id for c in ap.base} == {20, 21, 22}
    assert ap.destaque == {20, 22} and ap.valor == pytest.approx(66.7)


def test_resolvidos_pela_equipe_sobre_o_total_do_mes():
    ap = apurar('resolucao_equipe', DADOS, 2026, 3, EQ)
    # Março: 5 solucionados válidos (1,2,3,5,6); a equipe (Ana+Bia) resolveu 4; o 6 é de fora.
    assert len(ap.base) == 5 and ap.destaque == {1, 2, 3, 5} and ap.valor == 80.0
    assert apurar('resolucao_equipe', DADOS, 2026, 3, Escopo('equipe', grupos=frozenset({N1}))).valor is None
    assert apurar('resolucao_equipe', DADOS, 2026, 3, P_ANA).valor is None


def test_sem_vinculo_nao_calcula():
    ap = apurar('chamados', DADOS, 2026, 3, Escopo('pessoa', usuario=None))
    assert ap.valor is None and 'sem vínculo' in ap.observacao


def test_consolidar_periodo():
    aps = [apurar('sla', DADOS, 2026, m, P_ANA) for m in (3, 4)]
    assert consolidar('sla', aps) == pytest.approx(33.3)                # 1 no prazo de 3 com prazo (mar+abr)
    assert consolidar('chamados', [apurar('chamados', DADOS, 2026, m, P_ANA) for m in (3, 4)]) == 4


def test_categoria_indevida():
    raiz = '0 - Chamado Indevido'
    assert categoria_indevida(raiz, raiz)
    assert categoria_indevida(raiz + ' > 0.2 - Chamado Duplicado', raiz)
    assert categoria_indevida('0. Chamado Indevido > 0.1. Não é assunto da TI', raiz)   # numeração antiga
    assert not categoria_indevida('10 - Telecom', raiz)
    assert not categoria_indevida('Atendimento ao Advogado > Chamado Indevido', raiz)


def test_filtro_de_entidade(monkeypatch):
    from gestao.glpi.fonte import FonteMySQL, configuracao
    monkeypatch.delenv('GLPI_ENTIDADES', raising=False)
    assert configuracao()['entidades'] == (0,)                          # padrão: só a entidade da TI
    sql, params = FonteMySQL(configuracao())._entidade()
    assert 'entities_id IN (%s)' in sql and params == (0,)
    monkeypatch.setenv('GLPI_ENTIDADES', '0, 3')
    assert FonteMySQL(configuracao())._entidade()[1] == (0, 3)
    monkeypatch.setenv('GLPI_ENTIDADES', '')
    assert FonteMySQL(configuracao())._entidade() == ('', ())           # vazio = todas


def test_sugerir_usuario_pelo_nome():
    us = [{'id': 1, 'nome': 'José Antônio Silva', 'name': 'jose', 'is_active': 1},
          {'id': 2, 'nome': 'Maria Souza', 'name': 'maria', 'is_active': 1},
          {'id': 3, 'nome': 'Maria Lima', 'name': 'mlima', 'is_active': 1}]
    assert sugerir_usuario('Jose Antonio', us) == 1
    assert sugerir_usuario('Maria', us) is None                        # ambíguo: não sugere


# ── Página ─────────────────────────────────────────────────────────────────
class FonteFalsa:
    configurada = True

    def carregar(self, ano, meses):
        return DADOS

    def usuarios(self):
        return [{'id': ANA, 'nome': 'Ana Silva', 'name': 'ana', 'is_active': 1},
                {'id': OUTRO, 'nome': 'Fulano Externo', 'name': 'fulano', 'is_active': 1}]

    def grupos(self):
        return [{'id': N1, 'completename': 'TI > N1'}, {'id': N2, 'completename': 'TI > N2'}]

    def tecnicos_recentes(self, dias=180):
        return {ANA, OUTRO}

    def limpar_cache(self):
        pass

    def link_chamado(self, id_):
        return f'https://glpi.exemplo/front/ticket.form.php?id={id_}'


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    monkeypatch.setenv('ADMIN_PASSWORD', 'senha-admin-123')
    app = create_app({'TESTING': True, 'SECRET_KEY': 't', 'GLPI_FONTE': FonteFalsa(),
                      'SQLALCHEMY_DATABASE_URI': f'sqlite:///{tmp_path / "t.db"}'})
    with app.app_context():
        eq = Equipe(nome='N1', glpi_grupos='1')
        ana = Pessoa(nome='Ana', equipe=eq, glpi_usuario_id=ANA)
        bia = Pessoa(nome='Bia', equipe=eq)                            # sem vínculo ainda
        ind = Indicador(nome='Chamados', unidade='un', metrica_glpi='chamados')
        db.session.add_all([eq, ana, bia, ind])
        db.session.flush()
        meta = Meta(ano=2026, indicador=ind, pessoa=ana, alvo=3)
        db.session.add(meta)
        db.session.commit()
        app.ids = {'meta': meta.id, 'ana': ana.id, 'bia': bia.id, 'eq': eq.id}
    c = app.test_client()
    tok = re.search(r'name="_csrf" value="([^"]+)"', c.get('/login').get_data(as_text=True)).group(1)
    c.post('/login', data={'_csrf': tok, 'username': 'admin', 'senha': 'senha-admin-123'})
    # O login renova a sessão (e o token CSRF).
    c.token = re.search(r'name="_csrf" value="([^"]+)"', c.get('/').get_data(as_text=True)).group(1)
    c.app = app
    return c


def test_pagina_apuracao_e_aplicar(cliente):
    ids = cliente.app.ids
    html = cliente.get('/glpi/?ano=2026&periodo=M3').get_data(as_text=True)
    assert 'Fulano Externo' in html                                    # não vinculado aparece na conferência
    assert f'name="aplicar" value="{ids["meta"]}-3" checked' in html  # GLPI=3, nada lançado -> marcado

    r = cliente.post('/glpi/aplicar', data={'_csrf': cliente.token, 'ano': 2026, 'periodo': 'M3',
                                            'aplicar': f'{ids["meta"]}-3', f'valor-{ids["meta"]}-3': '3.0'},
                     follow_redirects=True)
    assert '1 resultado(s) do GLPI aplicado(s)' in r.get_data(as_text=True)
    with cliente.app.app_context():
        assert Resultado.query.filter_by(meta_id=ids['meta'], mes=3).one().realizado == 3.0


def test_drilldown_lista_chamados(cliente):
    html = cliente.get(f'/glpi/chamados?ano=2026&periodo=M3&metrica=sla&tipo=pessoa&id={cliente.app.ids["ana"]}'
                       ).get_data(as_text=True)
    assert 'ticket.form.php?id=1' in html and 'ticket.form.php?id=2' in html
    assert 'ticket.form.php?id=4' not in html                          # indevido não aparece na base


def test_vinculos_sugere_e_salva(cliente):
    ids = cliente.app.ids
    html = cliente.get('/glpi/vinculos').get_data(as_text=True)
    assert 'TI &gt; N2' in html
    cliente.post('/glpi/vinculos', data={'_csrf': cliente.token, f'usuario-{ids["bia"]}': str(BIA),
                                         f'grupos-presentes-{ids["eq"]}': '1', f'grupos-{ids["eq"]}': ['1', '2']})
    with cliente.app.app_context():
        assert db.session.get(Pessoa, ids['bia']).glpi_usuario_id == BIA
        assert db.session.get(Equipe, ids['eq']).grupos_glpi == {1, 2}


def test_sem_configuracao_mostra_instrucoes(tmp_path, monkeypatch):
    for v in ('GLPI_DB_HOST', 'GLPI_DB_USER'):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv('ADMIN_PASSWORD', 'senha-admin-123')
    app = create_app({'TESTING': True, 'SECRET_KEY': 't', 'SQLALCHEMY_DATABASE_URI': f'sqlite:///{tmp_path / "t.db"}'})
    c = app.test_client()
    tok = re.search(r'name="_csrf" value="([^"]+)"', c.get('/login').get_data(as_text=True)).group(1)
    c.post('/login', data={'_csrf': tok, 'username': 'admin', 'senha': 'senha-admin-123'})
    assert 'GLPI não configurado' in c.get('/glpi/').get_data(as_text=True)
