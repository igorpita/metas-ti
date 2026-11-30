"""Login por sessão, proteção CSRF e controle por perfil."""
import secrets
from functools import wraps
from urllib.parse import urlparse

from flask import (Blueprint, abort, flash, g, redirect, render_template, request,
                   session, url_for)

from .models import Usuario, db

bp = Blueprint('auth', __name__)

ROTAS_PUBLICAS = {'auth.login', 'static'}


def csrf_token():
    if '_csrf' not in session:
        session['_csrf'] = secrets.token_urlsafe(32)
    return session['_csrf']


def registrar(app):
    app.jinja_env.globals['csrf_token'] = csrf_token

    @app.before_request
    def carregar_usuario_e_proteger():
        g.usuario = None
        uid = session.get('uid')
        if uid:
            u = db.session.get(Usuario, uid)
            if u and u.ativo:
                g.usuario = u
            else:
                session.clear()

        if request.method == 'POST':
            enviado = request.form.get('_csrf') or request.headers.get('X-CSRF-Token', '')
            if not secrets.compare_digest(enviado, session.get('_csrf', '')):
                abort(400, 'Sessão expirada ou formulário inválido. Recarregue a página.')

        if request.endpoint not in ROTAS_PUBLICAS and g.usuario is None:
            return redirect(url_for('auth.login', next=request.full_path))

    @app.context_processor
    def usuario_no_template():
        return {'usuario': g.get('usuario')}


def requer_edicao(f):
    @wraps(f)
    def interna(*args, **kwargs):
        if not g.usuario.pode_editar:
            abort(403)
        return f(*args, **kwargs)
    return interna


def requer_admin(f):
    @wraps(f)
    def interna(*args, **kwargs):
        if not g.usuario.is_admin:
            abort(403)
        return f(*args, **kwargs)
    return interna


def _destino_seguro(alvo):
    if not alvo:
        return url_for('paineis.painel')
    p = urlparse(alvo)
    if p.scheme or p.netloc or not alvo.startswith('/'):
        return url_for('paineis.painel')
    return alvo


@bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        senha = request.form.get('senha', '')
        u = Usuario.query.filter_by(username=username).first()
        if u and u.ativo and u.senha_confere(senha):
            session.clear()
            session['uid'] = u.id
            csrf_token()
            return redirect(_destino_seguro(request.args.get('next')))
        flash('Usuário ou senha inválidos.', 'erro')
    return render_template('login.html')


@bp.route('/logout', methods=['POST'])
def logout():
    session.clear()
    return redirect(url_for('auth.login'))
