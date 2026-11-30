import os
import secrets
from pathlib import Path

import click
from flask import Flask

from .models import Usuario, db

NOME_BANCO = 'gestao_metas.db'


def _chave_secreta(data_dir: Path):
    """SECRET_KEY do ambiente; senão gera uma e persiste em DATA_DIR/.secret_key."""
    chave = os.environ.get('SECRET_KEY', '').strip()
    if chave:
        return chave
    arquivo = data_dir / '.secret_key'
    if arquivo.exists():
        return arquivo.read_text(encoding='utf-8').strip()
    chave = secrets.token_hex(32)
    arquivo.write_text(chave, encoding='utf-8')
    try:
        os.chmod(arquivo, 0o600)
    except OSError:
        pass
    return chave


def _criar_admin_inicial():
    if Usuario.query.count():
        return
    senha = os.environ.get('ADMIN_PASSWORD', '').strip()
    gerada = not senha
    if gerada:
        senha = secrets.token_urlsafe(12)
    admin = Usuario(username='admin', nome='Administrador', papel='admin')
    admin.definir_senha(senha)
    db.session.add(admin)
    db.session.commit()
    if gerada:
        print(f'Usuário "admin" criado. Senha gerada (troque após o primeiro acesso): {senha}', flush=True)
    else:
        print('Usuário "admin" criado com a senha de ADMIN_PASSWORD.', flush=True)


# Colunas adicionadas depois da primeira versão do esquema: (tabela, coluna, tipo SQL).
# create_all() não altera tabelas existentes, então elas são acrescentadas aqui (só ADD COLUMN, nunca remove).
COLUNAS_NOVAS = [
    ('pessoas', 'glpi_usuario_id', 'INTEGER'),
    ('equipes', 'glpi_grupos', 'VARCHAR(200)'),
    ('indicadores', 'metrica_glpi', 'VARCHAR(30)'),
]


def _atualizar_esquema():
    from sqlalchemy import inspect, text
    insp = inspect(db.engine)
    with db.engine.begin() as con:
        for tabela, coluna, tipo in COLUNAS_NOVAS:
            if coluna not in {c['name'] for c in insp.get_columns(tabela)}:
                con.execute(text(f'ALTER TABLE {tabela} ADD COLUMN {coluna} {tipo}'))


def create_app(config=None):
    data_dir = Path(os.environ.get('DATA_DIR', Path(__file__).resolve().parent.parent / 'data'))
    data_dir.mkdir(parents=True, exist_ok=True)

    app = Flask(__name__)
    app.config.update(
        DATA_DIR=data_dir,
        SQLALCHEMY_DATABASE_URI=os.environ.get('DATABASE_URL', f'sqlite:///{data_dir / NOME_BANCO}'),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=os.environ.get('SESSION_COOKIE_SECURE', '0') == '1',
        MAX_CONTENT_LENGTH=5 * 1024 * 1024,
    )
    if config:
        app.config.update(config)
    if not app.config.get('SECRET_KEY'):
        app.config['SECRET_KEY'] = _chave_secreta(data_dir)

    db.init_app(app)

    from . import seguranca, filtros
    from .glpi.fonte import FonteMySQL
    from .views import cadastros, glpi, lancamentos, metas, paineis, usuarios
    seguranca.registrar(app)
    filtros.registrar(app)
    for bp in (seguranca.bp, paineis.bp, lancamentos.bp, metas.bp, cadastros.bp, usuarios.bp, glpi.bp):
        app.register_blueprint(bp)
    # Fonte de chamados do GLPI (os testes injetam uma fonte falsa via config GLPI_FONTE).
    app.extensions['glpi_fonte'] = app.config.get('GLPI_FONTE') or FonteMySQL()

    @app.cli.command('definir-senha')
    @click.argument('username')
    def definir_senha(username):
        """Define a senha de um usuário (pede a senha sem exibi-la)."""
        u = Usuario.query.filter_by(username=username).first()
        if not u:
            raise click.ClickException(f'Usuário "{username}" não existe.')
        senha = click.prompt('Nova senha', hide_input=True, confirmation_prompt=True)
        if len(senha) < 8:
            raise click.ClickException('A senha precisa ter pelo menos 8 caracteres.')
        u.definir_senha(senha)
        u.ativo = True
        db.session.commit()
        click.echo(f'Senha de "{username}" atualizada.')

    with app.app_context():
        db.create_all()
        _atualizar_esquema()
        if app.config.get('CRIAR_ADMIN_INICIAL', True):
            _criar_admin_inicial()

    return app
