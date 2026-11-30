"""Usuários do sistema (gestores) e backup do banco. Somente administradores."""
import io
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template,
                   request, send_file, url_for)

from ..models import Usuario, db
from ..seguranca import requer_admin

bp = Blueprint('usuarios', __name__, url_prefix='/usuarios')

SENHA_MINIMA = 8


@bp.route('/')
@requer_admin
def lista():
    return render_template('usuarios.html', usuarios=Usuario.query.order_by(Usuario.nome).all(),
                           papeis=Usuario.PAPEIS, senha_minima=SENHA_MINIMA)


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


@bp.route('/backup')
@requer_admin
def backup():
    """Cópia consistente do banco SQLite (API de backup do sqlite, segura com o app rodando)."""
    uri = current_app.config['SQLALCHEMY_DATABASE_URI']
    if not uri.startswith('sqlite:///'):
        abort(400, 'Backup pela interface só está disponível para SQLite.')
    with tempfile.TemporaryDirectory() as tmp:
        destino_path = Path(tmp) / 'backup.db'
        origem = sqlite3.connect(uri.removeprefix('sqlite:///'))
        destino = sqlite3.connect(destino_path)
        origem.backup(destino)
        origem.close()
        destino.close()
        conteudo = io.BytesIO(destino_path.read_bytes())
    nome = f'gestao_metas_{datetime.now():%Y%m%d_%H%M}.db'
    return send_file(conteudo, as_attachment=True, download_name=nome,
                     mimetype='application/vnd.sqlite3')
