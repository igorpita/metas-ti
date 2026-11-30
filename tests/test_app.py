"""Fluxo completo pela interface: cadastro -> metas -> lançamento -> ranking -> book."""
import re

import pytest

from gestao import create_app
from gestao.models import Equipe, Indicador, Meta, Pessoa, Resultado, Usuario, db


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    monkeypatch.setenv('ADMIN_PASSWORD', 'senha-admin-123')
    app = create_app({'TESTING': True, 'SECRET_KEY': 'teste',
                      'SQLALCHEMY_DATABASE_URI': f'sqlite:///{tmp_path / "t.db"}'})
    yield app


def _csrf(client, url='/login'):
    html = client.get(url).get_data(as_text=True)
    return re.search(r'name="_csrf" value="([^"]+)"', html).group(1)


def _login(client, user='admin', senha='senha-admin-123'):
    token = _csrf(client)
    return client.post('/login', data={'_csrf': token, 'username': user, 'senha': senha})


@pytest.fixture
def cliente(app):
    c = app.test_client()
    assert _login(c).status_code == 302
    c.token = _csrf(c, '/')
    return c


def test_exige_login(app):
    r = app.test_client().get('/ranking')
    assert r.status_code == 302 and '/login' in r.headers['Location']


def test_login_errado(app):
    r = _login(app.test_client(), senha='errada')
    assert 'inválidos' in r.get_data(as_text=True)


def test_post_sem_csrf_e_rejeitado(cliente):
    r = cliente.post('/cadastros/equipes/salvar', data={'nome': 'X'})
    assert r.status_code == 400


def test_fluxo_completo(app, cliente):
    t = cliente.token
    cliente.post('/cadastros/equipes/salvar', data={'_csrf': t, 'nome': 'N1', 'ordem': 1})
    cliente.post('/cadastros/equipes/salvar', data={'_csrf': t, 'nome': 'Infra', 'ordem': 2})
    with app.app_context():
        n1, infra = Equipe.query.order_by(Equipe.ordem).all()
        n1_id, infra_id = n1.id, infra.id
    for nome, eq in [('Ana', n1_id), ('Bia', n1_id), ('Caio', infra_id)]:
        cliente.post('/cadastros/pessoas/salvar', data={'_csrf': t, 'nome': nome, 'equipe_id': eq, 'ativo': '1'})
    cliente.post('/cadastros/indicadores/salvar', data={
        '_csrf': t, 'nome': 'Chamados', 'unidade': 'un', 'sentido': 'maior', 'tolerancia': '5', 'ativo': '1'})
    cliente.post('/cadastros/indicadores/salvar', data={
        '_csrf': t, 'nome': 'Incidentes', 'unidade': 'un', 'sentido': 'menor', 'tolerancia': '10', 'ativo': '1'})
    with app.app_context():
        cham, inc = Indicador.query.order_by(Indicador.id).all()
        cham_id, inc_id = cham.id, inc.id

    # Metas: Chamados para todos da N1 (alvo 100), Incidentes para Caio (alvo 4), e uma coletiva.
    cliente.post('/metas/nova', data={'_csrf': t, 'ano': 2026, 'equipe': n1_id,
                                      'indicador_id': cham_id, 'destino': 'todos', 'alvo': '100', 'peso': '1'})
    with app.app_context():
        caio = Pessoa.query.filter_by(nome='Caio').one()
        caio_id = caio.id
    cliente.post('/metas/nova', data={'_csrf': t, 'ano': 2026, 'equipe': infra_id,
                                      'indicador_id': inc_id, 'destino': str(caio_id), 'alvo': '4'})
    cliente.post('/metas/nova', data={'_csrf': t, 'ano': 2026, 'equipe': n1_id,
                                      'indicador_id': cham_id, 'destino': 'equipe', 'alvo': '200'})
    # Repetir não duplica.
    r = cliente.post('/metas/nova', data={'_csrf': t, 'ano': 2026, 'equipe': n1_id, 'indicador_id': cham_id,
                                          'destino': 'todos', 'alvo': '100'}, follow_redirects=True)
    assert 'já existia' in r.get_data(as_text=True)

    with app.app_context():
        metas = {(m.pessoa.nome if m.pessoa else 'equipe'): m.id for m in Meta.query.all()}
    assert len(metas) == 4

    # Lançamento de março da N1 (com vírgula decimal e um alvo excepcional para Bia).
    form = {'_csrf': t, 'ano': 2026, 'mes': 3, 'equipe': n1_id,
            f'r-{metas["Ana"]}': '95', f'a-{metas["Ana"]}': '',
            f'r-{metas["Bia"]}': '60,5', f'a-{metas["Bia"]}': '50',
            f'r-{metas["equipe"]}': '', f'a-{metas["equipe"]}': ''}
    r = cliente.post('/lancamentos/', data=form, follow_redirects=True)
    assert '2 lançamento(s) salvo(s)' in r.get_data(as_text=True)
    cliente.post('/lancamentos/', data={'_csrf': t, 'ano': 2026, 'mes': 3, 'equipe': infra_id,
                                        f'r-{metas["Caio"]}': '5', f'a-{metas["Caio"]}': ''})

    # Valor inválido: nada é salvo e o que foi digitado volta na tela.
    r = cliente.post('/lancamentos/', data={**form, f'r-{metas["Ana"]}': 'abc'})
    assert r.status_code == 400 and 'value="abc"' in r.get_data(as_text=True)
    with app.app_context():
        assert Resultado.query.count() == 3

    # Ranking geral: Bia 110 (60,5 / 50 com teto) > Ana 95 > Caio 80 (4/5).
    html = cliente.get('/ranking?ano=2026&periodo=T1').get_data(as_text=True)
    assert html.index('Bia') < html.index('Ana') < html.index('Caio')
    assert '110,0' in html and '95,0' in html and '80,0' in html

    html = cliente.get(f'/book/{caio_id}?ano=2026&periodo=T1').get_data(as_text=True)
    assert 'Incidentes' in html and '3º' in html and '<svg' in html
    assert '3 book(s)' in cliente.get('/books?ano=2026').get_data(as_text=True)
    html = cliente.get(f'/books?ano=2026&pessoa={caio_id}').get_data(as_text=True)
    assert '1 book(s)' in html and f'value="{caio_id}" selected' in html
    # Trocou para uma equipe de que a pessoa não faz parte: mostra todos da equipe.
    assert '2 book(s)' in cliente.get(f'/books?ano=2026&equipe={n1_id}&pessoa={caio_id}').get_data(as_text=True)
    assert cliente.get('/?ano=2026').status_code == 200
    assert cliente.get(f'/metas/?ano=2026&equipe={n1_id}').status_code == 200
    assert cliente.get(f'/lancamentos/?ano=2026&mes=3&equipe={n1_id}').status_code == 200

    # Apagar o realizado remove o lançamento.
    cliente.post('/lancamentos/', data={**form, f'r-{metas["Ana"]}': '', f'a-{metas["Bia"]}': '50'})
    with app.app_context():
        assert Resultado.query.count() == 2

    # Pessoa com metas não pode ser excluída (só desativada).
    r = cliente.post(f'/cadastros/pessoas/{caio_id}/excluir', data={'_csrf': t}, follow_redirects=True)
    assert 'Desative' in r.get_data(as_text=True)


def test_leitor_nao_edita(app, cliente):
    t = cliente.token
    cliente.post('/usuarios/salvar', data={'_csrf': t, 'nome': 'Leitor', 'username': 'leitor',
                                           'papel': 'leitor', 'senha': 'senha-leitor', 'ativo': '1'})
    c = app.test_client()
    _login(c, 'leitor', 'senha-leitor')
    tok = _csrf(c, '/')
    assert c.post('/cadastros/equipes/salvar', data={'_csrf': tok, 'nome': 'X'}).status_code == 403
    assert c.get('/usuarios/').status_code == 403
    assert c.get('/ranking').status_code == 200


def test_admin_nao_remove_proprio_acesso(app, cliente):
    with app.app_context():
        admin_id = Usuario.query.filter_by(username='admin').one().id
    r = cliente.post('/usuarios/salvar', data={'_csrf': cliente.token, 'id': admin_id, 'nome': 'Adm',
                                               'username': 'admin', 'papel': 'gestor', 'ativo': '1'},
                     follow_redirects=True)
    assert 'próprio acesso' in r.get_data(as_text=True)


def test_backup(cliente):
    r = cliente.get('/usuarios/backup')
    assert r.status_code == 200 and r.data[:15] == b'SQLite format 3'
