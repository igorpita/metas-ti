"""Usuários do sistema (gestores), backup e restauração do banco. Somente administradores."""
import io
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template,
                   request, send_file, session, url_for)

from ..models import Usuario, db
from ..seguranca import requer_admin

bp = Blueprint('usuarios', __name__, url_prefix='/usuarios')

SENHA_MINIMA = 8
TABELAS_OBRIGATORIAS = {'usuarios', 'equipes', 'pessoas', 'indicadores', 'metas', 'resultados'}
CONFIRMACAO = 'RESTAURAR'   # palavra que o administrador digita para confirmar a restauração
COPIAS_MANTIDAS = 5         # cópias automáticas "antes da restauração" guardadas em DATA_DIR/backups


@bp.route('/')
@requer_admin
def lista():
    return render_template('usuarios.html', usuarios=Usuario.query.order_by(Usuario.nome).all(),
                           papeis=Usuario.PAPEIS, senha_minima=SENHA_MINIMA, confirmacao=CONFIRMACAO,
                           limite_mb=current_app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024))


@bp.route('/salvar', methods=['POST'])
@requer_admin
def salvar():
    uid = request.form.get('id', type=int)
    u = db.session.get(Usuario, uid) if uid else Usuario()
    if uid and not u:
        abort(404)
    username = (request.form.get('username') or '').strip().lower()
    nome = (request.form.get('nome') or '').strip()
    papel = request.form.get('papel')
    senha = request.form.get('senha') or ''
    ativo = bool(request.form.get('ativo'))

    erro = None
    if not username or not nome:
        erro = 'Usuário e nome são obrigatórios.'
    elif papel not in Usuario.PAPEIS:
        erro = 'Perfil inválido.'
    elif Usuario.query.filter(Usuario.username == username, Usuario.id != u.id).first():
        erro = f'O usuário "{username}" já existe.'
    elif (not uid or senha) and len(senha) < SENHA_MINIMA:
        erro = f'A senha precisa ter pelo menos {SENHA_MINIMA} caracteres.'
    elif u.id == g.usuario.id and (papel != 'admin' or not ativo):
        erro = 'Você não pode tirar o próprio acesso de administrador.'
    if erro:
        flash(erro, 'erro')
        return redirect(url_for('.lista'))

    u.username, u.nome, u.papel, u.ativo = username, nome, papel, ativo
    if senha:
        u.definir_senha(senha)
    db.session.add(u)
    db.session.commit()
    flash(f'Usuário "{username}" salvo.', 'ok')
    return redirect(url_for('.lista'))


def _caminho_banco():
    uri = current_app.config['SQLALCHEMY_DATABASE_URI']
    if not uri.startswith('sqlite:///'):
        abort(400, 'Backup e restauração pela interface só estão disponíveis para SQLite.')
    return Path(uri.removeprefix('sqlite:///'))


def _copiar(origem, destino):
    """Copia um banco SQLite sobre outro pela API de backup do sqlite.

    É segura com o app rodando: o destino é regravado no próprio arquivo, sob o bloqueio do SQLite,
    então as conexões abertas (inclusive as dos outros workers) passam a enxergar o conteúdo novo.
    """
    src, dst = sqlite3.connect(origem), sqlite3.connect(destino, timeout=30)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()


@bp.route('/backup')
@requer_admin
def backup():
    """Baixa uma cópia consistente do banco."""
    banco = _caminho_banco()
    with tempfile.TemporaryDirectory() as tmp:
        destino = Path(tmp) / 'backup.db'
        _copiar(banco, destino)
        conteudo = io.BytesIO(destino.read_bytes())
    nome = f'gestao_metas_{datetime.now():%Y%m%d_%H%M}.db'
    return send_file(conteudo, as_attachment=True, download_name=nome,
                     mimetype='application/vnd.sqlite3')


def _validar_backup(caminho):
    """Devolve a mensagem de erro se o arquivo não puder substituir o banco, ou None se puder."""
    with open(caminho, 'rb') as f:
        if f.read(16) != b'SQLite format 3\x00':
            return 'O arquivo enviado não é um banco SQLite.'
    con = sqlite3.connect(caminho)
    try:
        if con.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            return 'O arquivo enviado está corrompido.'
        tabelas = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if 'people' in tabelas and 'usuarios' not in tabelas:
            return ('Este é um banco da versão 1. Converta-o antes com scripts/migrar_v1.py '
                    'e envie o gestao_metas.db gerado.')
        if not TABELAS_OBRIGATORIAS <= tabelas:
            return 'O arquivo enviado não é um backup deste sistema.'
        admins = con.execute("SELECT COUNT(*) FROM usuarios WHERE papel = 'admin' AND ativo").fetchone()[0]
        if not admins:
            return 'O backup não tem nenhum administrador ativo; restaurá-lo deixaria o sistema sem acesso.'
    except sqlite3.DatabaseError:
        return 'O arquivo enviado não pôde ser lido como um backup deste sistema.'
    finally:
        con.close()
    return None


def _guardar_copia_atual(banco):
    """Salva o banco atual em DATA_DIR/backups antes de substituí-lo; mantém só as cópias mais recentes."""
    pasta = Path(current_app.config['DATA_DIR']) / 'backups'
    pasta.mkdir(parents=True, exist_ok=True)
    copia = pasta / f'antes_restauracao_{datetime.now():%Y%m%d_%H%M%S}.db'
    _copiar(banco, copia)
    for antiga in sorted(pasta.glob('antes_restauracao_*.db'))[:-COPIAS_MANTIDAS]:
        antiga.unlink(missing_ok=True)
    return copia


@bp.route('/restaurar', methods=['POST'])
@requer_admin
def restaurar():
    """Substitui todo o banco por um backup enviado (o banco atual é guardado antes)."""
    banco = _caminho_banco()
    arquivo = request.files.get('arquivo')
    if not arquivo or not arquivo.filename:
        flash('Escolha o arquivo de backup (.db).', 'erro')
        return redirect(url_for('.lista'))
    if (request.form.get('confirmacao') or '').strip().upper() != CONFIRMACAO:
        flash(f'Para restaurar, digite {CONFIRMACAO} no campo de confirmação.', 'erro')
        return redirect(url_for('.lista'))

    with tempfile.TemporaryDirectory() as tmp:
        enviado = Path(tmp) / 'enviado.db'
        arquivo.save(enviado)
        erro = _validar_backup(enviado)
        if erro:
            flash(erro, 'erro')
            return redirect(url_for('.lista'))
        copia = _guardar_copia_atual(banco)
        db.session.remove()
        db.engine.dispose()
        try:
            _copiar(enviado, banco)
        except sqlite3.Error:
            flash('Não foi possível gravar o banco agora (em uso). Nada foi alterado; tente de novo.', 'erro')
            return redirect(url_for('.lista'))

    # Backups de versões anteriores podem não ter tabelas/colunas mais novas.
    from .. import _atualizar_esquema
    db.create_all()
    _atualizar_esquema()

    current_app.logger.warning('Banco restaurado por "%s" a partir de "%s". Cópia anterior: %s',
                               g.usuario.username, arquivo.filename, copia)
    # Os usuários agora são os do backup: a sessão atual deixa de valer.
    session.clear()
    flash(f'Banco restaurado. Entre com um usuário do backup. O banco anterior foi guardado em backups/{copia.name}.',
          'ok')
    return redirect(url_for('auth.login'))
