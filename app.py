from flask import Flask, render_template, request, jsonify, send_file, abort, session, redirect, url_for
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import json
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).parent
# Use /app/data in Docker, otherwise use workspace directory
DATA_DIR = Path(os.environ.get('DATA_DIR', BASE_DIR / 'data'))
DATA_DIR.mkdir(exist_ok=True, parents=True)
SQLITE_FILE = DATA_DIR / 'metas.db'

app = Flask(__name__, template_folder=str(BASE_DIR / 'templates'))
app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{SQLITE_FILE}?timeout=30'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['JSON_SORT_KEYS'] = False


def load_secret_key():
    """Usa SECRET_KEY do ambiente; senão gera uma chave aleatória e a persiste em DATA_DIR/.secret_key."""
    env_key = os.environ.get('SECRET_KEY', '').strip()
    if env_key:
        return env_key
    key_file = DATA_DIR / '.secret_key'
    try:
        # O_EXCL evita que vários workers do Gunicorn gerem chaves diferentes ao mesmo tempo
        fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    return key_file.read_text().strip()


app.secret_key = load_secret_key()
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

VALID_ROLES = ('admin', 'gestor', 'visualizador')

from sqlalchemy import event
from sqlalchemy.engine import Engine

@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=10000")
    except Exception:
        pass
    finally:
        cursor.close()

db = SQLAlchemy(app)


class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    nome = db.Column(db.String(100), nullable=False)
    role = db.Column(db.String(20), nullable=False, default='gestor')  # 'admin', 'gestor', 'visualizador'
    ativo = db.Column(db.Boolean, default=True)

    def to_dict(self):
        return {
            'id': self.id,
            'username': self.username,
            'nome': self.nome,
            'role': self.role,
            'ativo': self.ativo
        }


def seed_default_user():
    try:
        if User.query.count() == 0:
            admin_pass = os.environ.get('ADMIN_PASSWORD', '').strip()
            generated = not admin_pass
            if generated:
                admin_pass = secrets.token_urlsafe(12)
            admin_user = User(
                username='admin',
                password_hash=generate_password_hash(admin_pass),
                nome='Administrador',
                role='admin',
                ativo=True
            )
            db.session.add(admin_user)
            db.session.commit()
            if generated:
                print(f"Usuário admin criado. Senha gerada (troque após o primeiro login): {admin_pass}")
            else:
                print("Usuário admin criado com a senha definida em ADMIN_PASSWORD.")
    except Exception as e:
        db.session.rollback()
        print("Error seeding default user:", e)


def get_current_user():
    user_id = session.get('user_id')
    if not user_id:
        return None
    return User.query.get(user_id)


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = get_current_user()
        if not user or not user.ativo:
            session.clear()
            if request.path.startswith('/api/'):
                return jsonify({'error': 'Não autenticado'}), 401
            return redirect(url_for('login_page'))
        return f(*args, **kwargs)
    return decorated_function



class Team(db.Model):
    __tablename__ = 'teams'
    id = db.Column(db.String, primary_key=True)
    name = db.Column(db.String, nullable=False)


class Person(db.Model):
    __tablename__ = 'people'
    id = db.Column(db.String, primary_key=True)
    nome = db.Column(db.String, nullable=False)
    team = db.Column(db.String, db.ForeignKey('teams.id'), nullable=True)
    ativo = db.Column(db.Boolean, default=True)
    cor = db.Column(db.String, nullable=True)
    cargo = db.Column(db.String, nullable=True)


class Indicator(db.Model):
    __tablename__ = 'indicators'
    id = db.Column(db.String, primary_key=True)
    team = db.Column(db.String, db.ForeignKey('teams.id'), nullable=True)
    nome = db.Column(db.String, nullable=False)
    unidade = db.Column(db.String, nullable=True)
    sentido = db.Column(db.String, nullable=True)
    metaPadrao = db.Column(db.Float, nullable=True)
    tolerancia = db.Column(db.Float, nullable=True)
    ativo = db.Column(db.Boolean, default=True)
    escopo = db.Column(db.String, nullable=True)
    fonte_dados = db.Column(db.String, default='manual')  # 'manual' ou 'glpi'
    glpi_metric = db.Column(db.String, nullable=True)
    glpi_group_id = db.Column(db.String, nullable=True)
    glpi_user_id = db.Column(db.String, nullable=True)


class GLPISettings(db.Model):
    __tablename__ = 'glpi_settings'
    id = db.Column(db.Integer, primary_key=True)
    url = db.Column(db.String(255), nullable=True)
    app_token = db.Column(db.String(255), nullable=True)
    user_token = db.Column(db.String(255), nullable=True)
    auto_sync = db.Column(db.Boolean, default=True)
    ultima_sincronizacao = db.Column(db.String(100), nullable=True)

    def to_dict(self):
        # Os tokens nunca são devolvidos ao navegador; só informamos se estão cadastrados.
        return {
            'id': self.id,
            'url': self.url or '',
            'has_app_token': bool(self.app_token),
            'has_user_token': bool(self.user_token),
            'auto_sync': self.auto_sync,
            'ultima_sincronizacao': self.ultima_sincronizacao or ''
        }



class Period(db.Model):
    __tablename__ = 'periods'
    id = db.Column(db.Integer, primary_key=True)
    year = db.Column(db.Integer, nullable=False, unique=True)
    months_json = db.Column(db.String, nullable=False)  # JSON list of months


class Value(db.Model):
    __tablename__ = 'values'
    id = db.Column(db.Integer, primary_key=True)
    scope = db.Column(db.String, nullable=False)  # 'team' or 'p_<id>'
    indicator_id = db.Column(db.String, db.ForeignKey('indicators.id'), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    month = db.Column(db.Integer, nullable=False)
    meta = db.Column(db.Float, nullable=True)
    realizado = db.Column(db.Float, nullable=True)


class Competency(db.Model):
    __tablename__ = 'competencies'
    id = db.Column(db.String, primary_key=True)
    tipo = db.Column(db.String, nullable=True)
    funcao = db.Column(db.String, nullable=True)
    colaborador = db.Column(db.String, nullable=True)
    equipe = db.Column(db.String, nullable=True)
    competencia = db.Column(db.String, nullable=False)
    categoria = db.Column(db.String, nullable=True)
    conhecimento_previo = db.Column(db.Text, nullable=True)
    conhecimento_ambiente = db.Column(db.Text, nullable=True)
    obrigatoriedade = db.Column(db.String, nullable=True)
    nivel_alvo_previo = db.Column(db.Integer, nullable=True, default=3)
    nivel_alvo_ambiente = db.Column(db.Integer, nullable=True, default=3)
    evidencia = db.Column(db.Text, nullable=True)
    observacoes = db.Column(db.Text, nullable=True)


class MemberCompetency(db.Model):
    __tablename__ = 'member_competencies'
    id = db.Column(db.String, primary_key=True)
    person_id = db.Column(db.String, db.ForeignKey('people.id'), nullable=False)
    competency_id = db.Column(db.String, db.ForeignKey('competencies.id'), nullable=False)
    nivel_atual_previo = db.Column(db.Integer, nullable=True, default=0)
    nivel_atual_ambiente = db.Column(db.Integer, nullable=True, default=0)
    plano_desenvolvimento = db.Column(db.Text, nullable=True)
    evidencia_apresentada = db.Column(db.Text, nullable=True)
    status_desenvolvimento = db.Column(db.String, nullable=True, default='Em desenvolvimento')
    data_ultima_avaliacao = db.Column(db.String, nullable=True)



def migrate_from_kv():
    # if old kv table exists, try to read it and populate relational tables
    import sqlite3
    conn = sqlite3.connect(SQLITE_FILE)
    cur = conn.cursor()
    try:
        cur.execute("SELECT value FROM kv WHERE key='db'")
        row = cur.fetchone()
        if row:
            data = json.loads(row[0])
            # clear existing
            db.session.query(Value).delete()
            db.session.query(Indicator).delete()
            db.session.query(Person).delete()
            db.session.query(Team).delete()
            db.session.query(Period).delete()
            db.session.commit()
            # insert teams from constants if present in indicators
            teams = set([i.get('team') for i in data.get('indicadores', []) if i.get('team')])
            for t in teams:
                db.session.add(Team(id=t, name=t))
            for p in data.get('pessoas', []):
                db.session.add(Person(id=p.get('id'), nome=p.get('nome'), team=p.get('team'), ativo=p.get('ativo', True), cor=p.get('cor'), cargo=p.get('cargo')))
            for ind in data.get('indicadores', []):
                db.session.add(Indicator(id=ind.get('id'), team=ind.get('team'), nome=ind.get('nome'), unidade=ind.get('unidade'), sentido=ind.get('sentido'), metaPadrao=ind.get('metaPadrao'), tolerancia=ind.get('tolerancia'), ativo=ind.get('ativo', True), escopo=ind.get('escopo')))
            for p in data.get('periodos', []):
                db.session.add(Period(year=p.get('year'), months_json=json.dumps(p.get('months', []))))
            for k,v in (data.get('valores') or {}).items():
                # key format: scope|id|year|month
                try:
                    scope, ind_id, year, month = k.split('|')
                    year = int(year); month = int(month)
                    meta = v.get('meta') if isinstance(v, dict) else None
                    realizado = v.get('realizado') if isinstance(v, dict) else None
                    db.session.add(Value(scope=scope, indicator_id=ind_id, year=year, month=month, meta=meta, realizado=realizado))
                except Exception:
                    continue
            db.session.commit()
    except Exception:
        pass
    finally:
        conn.close()


# -------------------- Auth & User Management Endpoints --------------------

@app.route('/login', methods=['GET', 'POST'])
def login_page():
    if request.method == 'GET':
        if session.get('user_id'):
            return redirect(url_for('index'))
        return render_template('login.html')
    
    # POST login
    data = request.get_json(silent=True) or request.form
    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    
    if not username or not password:
        if request.is_json:
            return jsonify({'error': 'Informe usuário e senha'}), 400
        return render_template('login.html', error='Informe usuário e senha')

    user = User.query.filter_by(username=username).first()
    if not user or not check_password_hash(user.password_hash, password):
        if request.is_json:
            return jsonify({'error': 'Usuário ou senha inválidos'}), 401
        return render_template('login.html', error='Usuário ou senha inválidos')

    if not user.ativo:
        if request.is_json:
            return jsonify({'error': 'Usuário desativado'}), 403
        return render_template('login.html', error='Usuário desativado')

    session.clear()
    session['user_id'] = user.id
    session['username'] = user.username
    session['nome'] = user.nome
    session['role'] = user.role

    if request.is_json:
        return jsonify({'status': 'ok', 'user': user.to_dict()})
    return redirect(url_for('index'))


@app.route('/api/login', methods=['POST'])
def api_login():
    return login_page()


@app.route('/logout')
@app.route('/api/logout', methods=['GET', 'POST'])
def logout():
    session.clear()
    if request.path.startswith('/api/'):
        return jsonify({'status': 'ok'})
    return redirect(url_for('login_page'))


@app.route('/api/me', methods=['GET'])
def api_me():
    user = get_current_user()
    if not user or not user.ativo:
        return jsonify({'error': 'Não autenticado'}), 401
    return jsonify(user.to_dict())


@app.route('/api/users', methods=['GET', 'POST'])
@login_required
def api_users():
    current_user = get_current_user()
    if current_user.role not in ('admin', 'gestor'):
        return jsonify({'error': 'Sem permissão para gerenciar usuários'}), 403

    if request.method == 'GET':
        users = User.query.order_by(User.id).all()
        return jsonify([u.to_dict() for u in users])

    # POST create user
    data = request.get_json() or {}
    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    nome = (data.get('nome') or '').strip()
    role = data.get('role') or 'gestor'

    if not username or not password or not nome:
        return jsonify({'error': 'Campos obrigatórios: usuário, senha e nome'}), 400

    if role not in VALID_ROLES:
        return jsonify({'error': 'Perfil inválido'}), 400
    if role == 'admin' and current_user.role != 'admin':
        return jsonify({'error': 'Apenas administradores podem criar outros administradores'}), 403

    if User.query.filter_by(username=username).first():
        return jsonify({'error': 'Nome de usuário já cadastrado'}), 400

    new_user = User(
        username=username,
        password_hash=generate_password_hash(password),
        nome=nome,
        role=role,
        ativo=data.get('ativo', True)
    )
    db.session.add(new_user)
    db.session.commit()
    return jsonify(new_user.to_dict())


@app.route('/api/users/<int:uid>', methods=['GET', 'PUT', 'DELETE'])
@login_required
def api_user_item(uid):
    current_user = get_current_user()
    if current_user.role not in ('admin', 'gestor') and current_user.id != uid:
        return jsonify({'error': 'Sem permissão'}), 403

    target_user = User.query.get(uid)
    if not target_user:
        return jsonify({'error': 'Usuário não encontrado'}), 404

    if request.method == 'GET':
        return jsonify(target_user.to_dict())

    # Gestor não pode alterar/excluir contas de administrador (ex.: trocar a senha do admin)
    if target_user.role == 'admin' and current_user.role != 'admin':
        return jsonify({'error': 'Apenas administradores podem alterar contas de administrador'}), 403

    if request.method == 'DELETE':
        if current_user.role != 'admin':
            return jsonify({'error': 'Apenas administradores podem excluir usuários'}), 403
        if target_user.id == current_user.id:
            return jsonify({'error': 'Você não pode excluir sua própria conta'}), 400
        db.session.delete(target_user)
        db.session.commit()
        return jsonify({'status': 'deleted'})

    # PUT
    data = request.get_json() or {}
    if 'nome' in data and data['nome'].strip():
        target_user.nome = data['nome'].strip()
    if 'password' in data and data['password']:
        target_user.password_hash = generate_password_hash(data['password'])
    if 'role' in data and current_user.role == 'admin':
        if data['role'] not in VALID_ROLES:
            return jsonify({'error': 'Perfil inválido'}), 400
        target_user.role = data['role']
    if 'ativo' in data and current_user.role == 'admin':
        target_user.ativo = bool(data['ativo'])

    db.session.commit()
    return jsonify(target_user.to_dict())


from glpi_service import GLPIService, GLPIError
from datetime import datetime


def get_glpi_service():
    cfg = GLPISettings.query.first()
    if cfg:
        return GLPIService(url=cfg.url, app_token=cfg.app_token, user_token=cfg.user_token)
    return GLPIService()


def ensure_default_glpi_indicators_mapped():
    """Garante que os indicadores padrão de chamados, SLA, N1, TMA e incidentes tenham fonte_dados='glpi' e glpi_metric definida."""
    glpi_defaults = {
        'cham_n1': ('glpi', 'chamados_resolvidos'),
        'sla_n1': ('glpi', 'sla_cumprido'),
        'taxa_n1': ('glpi', 'taxa_n1'),
        'cham_field': ('glpi', 'chamados_resolvidos'),
        'sla_field': ('glpi', 'sla_cumprido'),
        'tma_field': ('glpi', 'tma_minutos'),
        'cham_n2s': ('glpi', 'chamados_resolvidos'),
        'inc_n2s': ('glpi', 'incidentes'),
        'cham_n2i': ('glpi', 'chamados_resolvidos'),
        'inc_n2i': ('glpi', 'incidentes'),
    }
    for ind_id, (fonte, metric) in glpi_defaults.items():
        ind = Indicator.query.get(ind_id)
        if ind and (not ind.fonte_dados or ind.fonte_dados == 'manual' or not ind.glpi_metric):
            ind.fonte_dados = fonte
            ind.glpi_metric = metric
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()


def sync_all_glpi_indicators_internal():
    """
    Atualiza o 'realizado' dos indicadores com fonte GLPI.
    Nada é gravado se o GLPI não estiver configurado ou falhar: a operação inteira é desfeita
    e o erro é devolvido, em vez de preencher os indicadores com números simulados.
    """
    service = get_glpi_service()
    if not service.is_configured():
        return False, 'GLPI não configurado. Informe URL, App-Token e User-Token em Integração GLPI.'

    try:
        ensure_default_glpi_indicators_mapped()
        service.ensure_session()

        glpi_indicators = Indicator.query.filter_by(fonte_dados='glpi').all()
        periods = Period.query.all()
        people = Person.query.filter_by(ativo=True).all()

        existing_values = {
            (v.scope, v.indicator_id, v.year, v.month): v
            for v in Value.query.all()
        }

        def store(scope, ind, year, month, calc_val):
            key = (scope, ind.id, year, month)
            v = existing_values.get(key)
            if v:
                v.realizado = calc_val
            elif calc_val is not None:
                v = Value(scope=scope, indicator_id=ind.id, year=year, month=month,
                          meta=ind.metaPadrao, realizado=calc_val)
                db.session.add(v)
                existing_values[key] = v
            else:
                return 0
            return 1

        updated_count = 0
        for ind in glpi_indicators:
            if not ind.glpi_metric:
                continue

            escopo = (ind.escopo or 'equipe').lower()
            group_id = ind.glpi_group_id or ind.team

            if ind.glpi_user_id:
                target_people = [p for p in people if str(p.id) == str(ind.glpi_user_id)]
            else:
                target_people = [p for p in people if p.team == ind.team]

            for p in periods:
                months = json.loads(p.months_json) if p.months_json else list(range(12))
                for month in months:
                    if escopo in ('equipe', 'ambos'):
                        calc_val = service.calculate_metric(
                            metric_type=ind.glpi_metric, group_id=group_id,
                            year=p.year, month=month)
                        updated_count += store('team', ind, p.year, month, calc_val)

                    if escopo in ('membro', 'ambos'):
                        for person in target_people:
                            # Filtra os chamados pelo nome do técnico atribuído no GLPI
                            calc_val = service.calculate_metric(
                                metric_type=ind.glpi_metric, group_id=group_id,
                                year=p.year, month=month, person_name=person.nome)
                            updated_count += store(f"p_{person.id}", ind, p.year, month, calc_val)

        cfg = GLPISettings.query.first()
        if not cfg:
            cfg = GLPISettings()
            db.session.add(cfg)
        cfg.ultima_sincronizacao = datetime.utcnow().strftime('%d/%m/%Y %H:%M:%S')
        db.session.commit()
        return True, f"{updated_count} métricas mensais sincronizadas com o GLPI para equipes e fichas individuais."
    except GLPIError as e:
        db.session.rollback()
        return False, f"Sincronização cancelada, nenhum dado foi alterado: {e}"
    except Exception as e:
        db.session.rollback()
        return False, str(e)
    finally:
        service.kill_session()


def glpi_service_with_form_tokens(data):
    """Monta um GLPIService com os dados do formulário, usando os tokens salvos quando os campos vierem vazios."""
    cfg = GLPISettings.query.first()
    url = (data.get('url') or '').strip() or (cfg.url if cfg else '')
    app_token = (data.get('app_token') or '').strip() or (cfg.app_token if cfg else '')
    user_token = (data.get('user_token') or '').strip() or (cfg.user_token if cfg else '')
    return GLPIService(url=url, app_token=app_token, user_token=user_token)


# -------------------- Endpoints de Integração GLPI --------------------

@app.route('/api/glpi/config', methods=['GET', 'POST'])
@login_required
def api_glpi_config():
    try:
        cfg = GLPISettings.query.first()
        if not cfg:
            cfg = GLPISettings()
            db.session.add(cfg)
            db.session.commit()

        if request.method == 'GET':
            return jsonify(cfg.to_dict())

        current_user = get_current_user()
        if current_user.role not in ('admin', 'gestor'):
            return jsonify({'error': 'Perfil visualizador não tem permissão para alterar configurações.'}), 403

        data = request.get_json(silent=True) or {}
        cfg.url = (data.get('url') or '').strip()
        # Campo vazio = manter o token já salvo (o navegador nunca recebe o valor atual)
        if (data.get('app_token') or '').strip():
            cfg.app_token = data['app_token'].strip()
        if (data.get('user_token') or '').strip():
            cfg.user_token = data['user_token'].strip()
        cfg.auto_sync = bool(data.get('auto_sync', True))
        db.session.commit()
        return jsonify(cfg.to_dict())
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': f'Erro de banco de dados: {str(e)}'}), 500


@app.route('/api/glpi/test', methods=['POST'])
@login_required
def api_glpi_test():
    current_user = get_current_user()
    if current_user.role not in ('admin', 'gestor'):
        return jsonify({'status': 'error', 'message': 'Sem permissão'}), 403

    service = glpi_service_with_form_tokens(request.get_json(silent=True) or {})
    ok, msg = service.init_session()
    if ok:
        service.kill_session()
        return jsonify({'status': 'ok', 'message': 'Conexão com a API do GLPI estabelecida com sucesso!'})
    return jsonify({'status': 'error', 'message': msg}), 400


@app.route('/api/glpi/groups', methods=['GET'])
@login_required
def api_glpi_groups():
    service = get_glpi_service()
    if not service.is_configured():
        return jsonify([])
    try:
        return jsonify(service.get_groups())
    except GLPIError as e:
        return jsonify({'error': str(e)}), 502
    finally:
        service.kill_session()


@app.route('/api/glpi/technicians', methods=['GET'])
@login_required
def api_glpi_technicians():
    service = get_glpi_service()
    if not service.is_configured():
        return jsonify([])
    try:
        return jsonify(service.get_technicians())
    except GLPIError as e:
        return jsonify({'error': str(e)}), 502
    finally:
        service.kill_session()


@app.route('/api/glpi/sync', methods=['POST'])
@login_required
def api_glpi_sync():
    current_user = get_current_user()
    if current_user.role not in ('admin', 'gestor'):
        return jsonify({'error': 'Sem permissão'}), 403

    ok, msg = sync_all_glpi_indicators_internal()
    if ok:
        return jsonify({'status': 'ok', 'message': msg})
    return jsonify({'error': msg}), 502


@app.route('/api/glpi/import-teams-members', methods=['POST'])
@login_required
def api_glpi_import_teams_members():
    """
    Importa do GLPI os técnicos que pertencem aos grupos das equipes do Metas TI
    (N1, Field, N2 Sistemas, N2 Infra, Subgerência), já na equipe correta.
    Técnicos já cadastrados não são alterados.
    """
    current_user = get_current_user()
    if current_user.role not in ('admin', 'gestor'):
        return jsonify({'error': 'Sem permissão'}), 403

    service = get_glpi_service()
    if not service.is_configured():
        return jsonify({'error': 'GLPI não configurado. Informe URL, App-Token e User-Token antes de importar.'}), 400

    try:
        glpi_groups = service.get_groups()
        team_to_group = service.map_groups_to_teams(glpi_groups)
        if not team_to_group:
            return jsonify({'error': 'Nenhum grupo do GLPI corresponde às equipes do Metas TI (N1, FIELD, SISTEMAS, INFRAESTRUTURA, SUB).'}), 400

        techs_by_id = {t['id']: t for t in service.get_technicians()}

        people_created = 0
        skipped = 0
        seen = set()
        for team_id, glpi_group_id in team_to_group.items():
            if not Team.query.get(team_id):
                continue
            for uid in service.get_group_member_ids(glpi_group_id):
                if uid in seen:
                    continue  # técnico em mais de um grupo: fica na primeira equipe encontrada
                seen.add(uid)
                tech = techs_by_id.get(uid)
                if not tech:
                    continue  # usuário inativo no GLPI
                if Person.query.get(uid):
                    skipped += 1
                    continue
                db.session.add(Person(id=uid, nome=tech['name'], team=team_id, ativo=True, cargo='Técnico TI'))
                people_created += 1

        db.session.commit()
        missing = [TEAM for TEAM in ('n1', 'field', 'n2sis', 'n2infra', 'sub') if TEAM not in team_to_group]
        msg = f'Importado: {people_created} novos membros do GLPI ({skipped} já cadastrados).'
        if missing:
            msg += f' Equipes sem grupo correspondente no GLPI: {", ".join(missing)}.'
        return jsonify({'status': 'ok', 'message': msg})
    except GLPIError as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 502
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        service.kill_session()


@app.route('/')
@login_required
def index():
    return render_template('index.html')



def export_full_db_json():
    # build JSON structure compatible with original client
    res = {'indicadores': [], 'periodos': [], 'valores': {}, 'pessoas': [], 'competencias': [], 'avaliacoes_competencias': {}}
    for ind in Indicator.query.all():
        res['indicadores'].append({
            'id': ind.id, 'team': ind.team, 'nome': ind.nome, 'unidade': ind.unidade, 'sentido': ind.sentido,
            'metaPadrao': ind.metaPadrao, 'tolerancia': ind.tolerancia, 'ativo': ind.ativo, 'escopo': ind.escopo,
            'fonte_dados': ind.fonte_dados or 'manual',
            'glpi_metric': ind.glpi_metric,
            'glpi_group_id': ind.glpi_group_id,
            'glpi_user_id': ind.glpi_user_id
        })
    for p in Period.query.all():
        res['periodos'].append({'year': p.year, 'months': json.loads(p.months_json)})
    for person in Person.query.all():
        res['pessoas'].append({'id': person.id, 'nome': person.nome, 'team': person.team, 'ativo': person.ativo, 'cor': person.cor, 'cargo': person.cargo})
    for v in Value.query.all():
        key = f"{v.scope}|{v.indicator_id}|{v.year}|{v.month}"
        res['valores'][key] = {'meta': v.meta, 'realizado': v.realizado}
    for comp in Competency.query.all():
        res['competencias'].append({
            'id': comp.id, 'tipo': comp.tipo, 'funcao': comp.funcao, 'colaborador': comp.colaborador, 'equipe': comp.equipe,
            'competencia': comp.competencia, 'categoria': comp.categoria, 'conhecimento_previo': comp.conhecimento_previo,
            'conhecimento_ambiente': comp.conhecimento_ambiente, 'obrigatoriedade': comp.obrigatoriedade,
            'nivel_alvo_previo': comp.nivel_alvo_previo, 'nivel_alvo_ambiente': comp.nivel_alvo_ambiente,
            'evidencia': comp.evidencia, 'observacoes': comp.observacoes
        })
    for mc in MemberCompetency.query.all():
        key = f"{mc.person_id}|{mc.competency_id}"
        res['avaliacoes_competencias'][key] = {
            'person_id': mc.person_id, 'competency_id': mc.competency_id,
            'nivel_atual_previo': mc.nivel_atual_previo, 'nivel_atual_ambiente': mc.nivel_atual_ambiente,
            'plano_desenvolvimento': mc.plano_desenvolvimento, 'evidencia_apresentada': mc.evidencia_apresentada,
            'status_desenvolvimento': mc.status_desenvolvimento, 'data_ultima_avaliacao': mc.data_ultima_avaliacao
        }
    return res


@app.route('/api/db', methods=['GET', 'POST'])
@login_required
def api_db():
    current_user = get_current_user()
    if request.method == 'GET':
        return jsonify(export_full_db_json())
    if current_user and current_user.role == 'visualizador':
        return jsonify({'error': 'Perfil de visualizador não possui permissão para editar'}), 403
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400, 'JSON esperado')
    # replace relational content from provided JSON
    try:
        db.session.query(MemberCompetency).delete()
        db.session.query(Competency).delete()
        db.session.query(Value).delete()
        db.session.query(Indicator).delete()
        db.session.query(Person).delete()
        db.session.query(Team).delete()
        db.session.query(Period).delete()
        db.session.commit()
        # teams from indicators
        teams = set([i.get('team') for i in data.get('indicadores', []) if i.get('team')])
        for t in teams:
            db.session.add(Team(id=t, name=t))
        for p in data.get('pessoas', []):
            db.session.add(Person(id=p.get('id'), nome=p.get('nome'), team=p.get('team'), ativo=p.get('ativo', True), cor=p.get('cor'), cargo=p.get('cargo')))
        for ind in data.get('indicadores', []):
            db.session.add(Indicator(
                id=ind.get('id'), team=ind.get('team'), nome=ind.get('nome'), unidade=ind.get('unidade'),
                sentido=ind.get('sentido'), metaPadrao=ind.get('metaPadrao'), tolerancia=ind.get('tolerancia'),
                ativo=ind.get('ativo', True), escopo=ind.get('escopo'),
                fonte_dados=ind.get('fonte_dados', 'manual'),
                glpi_metric=ind.get('glpi_metric'),
                glpi_group_id=ind.get('glpi_group_id'),
                glpi_user_id=ind.get('glpi_user_id')
            ))
        for p in data.get('periodos', []):
            db.session.add(Period(year=p.get('year'), months_json=json.dumps(p.get('months', []))))
        for k,v in (data.get('valores') or {}).items():
            try:
                scope, ind_id, year, month = k.split('|')
                year = int(year); month = int(month)
                meta = v.get('meta') if isinstance(v, dict) else None
                realizado = v.get('realizado') if isinstance(v, dict) else None
                db.session.add(Value(scope=scope, indicator_id=ind_id, year=year, month=month, meta=meta, realizado=realizado))
            except Exception:
                continue
        for comp in (data.get('competencias') or []):
            db.session.add(Competency(
                id=comp.get('id'), tipo=comp.get('tipo'), funcao=comp.get('funcao'), colaborador=comp.get('colaborador'),
                equipe=comp.get('equipe'), competencia=comp.get('competencia'), categoria=comp.get('categoria'),
                conhecimento_previo=comp.get('conhecimento_previo'), conhecimento_ambiente=comp.get('conhecimento_ambiente'),
                obrigatoriedade=comp.get('obrigatoriedade'), nivel_alvo_previo=comp.get('nivel_alvo_previo'),
                nivel_alvo_ambiente=comp.get('nivel_alvo_ambiente'), evidencia=comp.get('evidencia'), observacoes=comp.get('observacoes')
            ))
        for k,v in (data.get('avaliacoes_competencias') or {}).items():
            if isinstance(v, dict):
                pid = v.get('person_id') or (k.split('|')[0] if '|' in k else None)
                cid = v.get('competency_id') or (k.split('|')[1] if '|' in k else None)
                if pid and cid:
                    db.session.add(MemberCompetency(
                        id=f"{pid}|{cid}", person_id=pid, competency_id=cid,
                        nivel_atual_previo=v.get('nivel_atual_previo', 0),
                        nivel_atual_ambiente=v.get('nivel_atual_ambiente', 0),
                        plano_desenvolvimento=v.get('plano_desenvolvimento'),
                        evidencia_apresentada=v.get('evidencia_apresentada'),
                        status_desenvolvimento=v.get('status_desenvolvimento', 'Em desenvolvimento'),
                        data_ultima_avaliacao=v.get('data_ultima_avaliacao')
                    ))
        db.session.commit()
        return jsonify({'status': 'ok'})
    except Exception as e:
        db.session.rollback()
        abort(500, str(e))


@app.route('/api/export')
@login_required
def api_export():
    data = export_full_db_json()
    path = BASE_DIR / 'export.json'
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
    return send_file(path, as_attachment=True, download_name='metas_ti_export.json')


@app.route('/api/import', methods=['POST'])
@login_required
def api_import():
    current_user = get_current_user()
    if current_user and current_user.role == 'visualizador':
        return jsonify({'error': 'Perfil de visualizador não possui permissão para importar'}), 403
    if 'file' not in request.files:
        abort(400, 'file missing')
    f = request.files['file']
    try:
        data = json.load(f)
    except Exception as e:
        abort(400, 'invalid json')
    # reuse POST /api/db logic
    req = app.test_request_context(json=data)
    with req:
        return api_db()



# -------------------- CRUD endpoints per model --------------------
def model_to_dict(obj):
    # Generic helper
    if isinstance(obj, Team):
        return {'id': obj.id, 'name': obj.name}
    if isinstance(obj, Person):
        return {'id': obj.id, 'nome': obj.nome, 'team': obj.team, 'ativo': obj.ativo, 'cor': obj.cor, 'cargo': obj.cargo}
    if isinstance(obj, Indicator):
        return {
            'id': obj.id, 'team': obj.team, 'nome': obj.nome, 'unidade': obj.unidade, 'sentido': obj.sentido,
            'metaPadrao': obj.metaPadrao, 'tolerancia': obj.tolerancia, 'ativo': obj.ativo, 'escopo': obj.escopo,
            'fonte_dados': obj.fonte_dados or 'manual',
            'glpi_metric': obj.glpi_metric,
            'glpi_group_id': obj.glpi_group_id,
            'glpi_user_id': obj.glpi_user_id
        }
    if isinstance(obj, Period):
        return {'id': obj.id, 'year': obj.year, 'months': json.loads(obj.months_json)}
    if isinstance(obj, Value):
        return {'id': obj.id, 'scope': obj.scope, 'indicator_id': obj.indicator_id, 'year': obj.year, 'month': obj.month, 'meta': obj.meta, 'realizado': obj.realizado}
    if isinstance(obj, Competency):
        return {'id': obj.id, 'tipo': obj.tipo, 'funcao': obj.funcao, 'colaborador': obj.colaborador, 'equipe': obj.equipe, 'competencia': obj.competencia, 'categoria': obj.categoria, 'conhecimento_previo': obj.conhecimento_previo, 'conhecimento_ambiente': obj.conhecimento_ambiente, 'obrigatoriedade': obj.obrigatoriedade, 'nivel_alvo_previo': obj.nivel_alvo_previo, 'nivel_alvo_ambiente': obj.nivel_alvo_ambiente, 'evidencia': obj.evidencia, 'observacoes': obj.observacoes}
    if isinstance(obj, MemberCompetency):
        return {'id': obj.id, 'person_id': obj.person_id, 'competency_id': obj.competency_id, 'nivel_atual_previo': obj.nivel_atual_previo, 'nivel_atual_ambiente': obj.nivel_atual_ambiente, 'plano_desenvolvimento': obj.plano_desenvolvimento, 'evidencia_apresentada': obj.evidencia_apresentada, 'status_desenvolvimento': obj.status_desenvolvimento, 'data_ultima_avaliacao': obj.data_ultima_avaliacao}
    return {}


@app.route('/api/teams', methods=['GET','POST'])
@login_required
def api_teams():
    if request.method=='GET':
        return jsonify([model_to_dict(t) for t in Team.query.all()])
    current_user = get_current_user()
    if current_user and current_user.role == 'visualizador':
        return jsonify({'error': 'Sem permissão'}), 403
    data=request.get_json() or {}
    t=Team(id=data.get('id') or f'team_{int(db.session.query(Team).count())+1}', name=data.get('name') or data.get('nome') or 'Unnamed')
    db.session.add(t); db.session.commit()
    return jsonify(model_to_dict(t))


@app.route('/api/teams/<tid>', methods=['GET','PUT','DELETE'])
@login_required
def api_team_item(tid):
    t=Team.query.get(tid)
    if not t:
        abort(404)
    if request.method=='GET':
        return jsonify(model_to_dict(t))
    current_user = get_current_user()
    if current_user and current_user.role == 'visualizador':
        return jsonify({'error': 'Sem permissão'}), 403
    if request.method=='DELETE':
        db.session.delete(t); db.session.commit(); return jsonify({'status':'deleted'})
    # PUT
    data=request.get_json() or {}
    t.name=data.get('name', t.name)
    db.session.commit()
    return jsonify(model_to_dict(t))


@app.route('/api/people', methods=['GET','POST'])
@login_required
def api_people():
    if request.method=='GET':
        return jsonify([model_to_dict(p) for p in Person.query.all()])
    current_user = get_current_user()
    if current_user and current_user.role == 'visualizador':
        return jsonify({'error': 'Sem permissão'}), 403
    data=request.get_json() or {}
    p=Person(id=data.get('id') or f'p_{int(db.session.query(Person).count())+1}', nome=data.get('nome') or 'Novo', team=data.get('team'), ativo=data.get('ativo', True), cor=data.get('cor'), cargo=data.get('cargo'))
    db.session.add(p); db.session.commit(); return jsonify(model_to_dict(p))


@app.route('/api/people/<pid>', methods=['GET','PUT','DELETE'])
@login_required
def api_person_item(pid):
    p=Person.query.get(pid)
    if not p: abort(404)
    if request.method=='GET': return jsonify(model_to_dict(p))
    current_user = get_current_user()
    if current_user and current_user.role == 'visualizador':
        return jsonify({'error': 'Sem permissão'}), 403
    if request.method=='DELETE': db.session.delete(p); db.session.commit(); return jsonify({'status':'deleted'})
    data=request.get_json() or {}
    p.nome=data.get('nome', p.nome); p.team=data.get('team', p.team); p.ativo=data.get('ativo', p.ativo); p.cor=data.get('cor', p.cor); p.cargo=data.get('cargo', p.cargo)
    db.session.commit(); return jsonify(model_to_dict(p))


@app.route('/api/indicators', methods=['GET','POST'])
@login_required
def api_indicators():
    if request.method=='GET': return jsonify([model_to_dict(i) for i in Indicator.query.all()])
    current_user = get_current_user()
    if current_user and current_user.role == 'visualizador':
        return jsonify({'error': 'Sem permissão'}), 403
    data=request.get_json() or {}
    ind=Indicator(
        id=data.get('id') or f'ind_{int(db.session.query(Indicator).count())+1}',
        team=data.get('team'), nome=data.get('nome') or 'Novo',
        unidade=data.get('unidade') or 'un', sentido=data.get('sentido') or 'maior',
        metaPadrao=data.get('metaPadrao') or 0, tolerancia=data.get('tolerancia') or 0,
        ativo=data.get('ativo', True), escopo=data.get('escopo') or 'equipe',
        fonte_dados=data.get('fonte_dados', 'manual'),
        glpi_metric=data.get('glpi_metric'),
        glpi_group_id=data.get('glpi_group_id'),
        glpi_user_id=data.get('glpi_user_id')
    )
    db.session.add(ind); db.session.commit(); return jsonify(model_to_dict(ind))


@app.route('/api/indicators/<iid>', methods=['GET','PUT','DELETE'])
@login_required
def api_indicator_item(iid):
    ind=Indicator.query.get(iid)
    if not ind: abort(404)
    if request.method=='GET': return jsonify(model_to_dict(ind))
    current_user = get_current_user()
    if current_user and current_user.role == 'visualizador':
        return jsonify({'error': 'Sem permissão'}), 403
    if request.method=='DELETE': db.session.delete(ind); db.session.commit(); return jsonify({'status':'deleted'})
    data=request.get_json() or {}
    ind.nome=data.get('nome', ind.nome); ind.team=data.get('team', ind.team); ind.unidade=data.get('unidade', ind.unidade); ind.sentido=data.get('sentido', ind.sentido); ind.metaPadrao=data.get('metaPadrao', ind.metaPadrao); ind.tolerancia=data.get('tolerancia', ind.tolerancia); ind.ativo=data.get('ativo', ind.ativo); ind.escopo=data.get('escopo', ind.escopo)
    ind.fonte_dados=data.get('fonte_dados', ind.fonte_dados)
    ind.glpi_metric=data.get('glpi_metric', ind.glpi_metric)
    ind.glpi_group_id=data.get('glpi_group_id', ind.glpi_group_id)
    ind.glpi_user_id=data.get('glpi_user_id', ind.glpi_user_id)
    db.session.commit(); return jsonify(model_to_dict(ind))



@app.route('/api/periods', methods=['GET','POST'])
@login_required
def api_periods():
    if request.method=='GET': return jsonify([model_to_dict(p) for p in Period.query.all()])
    current_user = get_current_user()
    if current_user and current_user.role == 'visualizador':
        return jsonify({'error': 'Sem permissão'}), 403
    data=request.get_json() or {}
    months=data.get('months') or []
    p=Period(year=data.get('year'), months_json=json.dumps(months))
    db.session.add(p); db.session.commit(); return jsonify(model_to_dict(p))


@app.route('/api/periods/<int:pid>', methods=['GET','PUT','DELETE'])
@login_required
def api_period_item(pid):
    p=Period.query.get(pid);
    if not p: abort(404)
    if request.method=='GET': return jsonify(model_to_dict(p))
    current_user = get_current_user()
    if current_user and current_user.role == 'visualizador':
        return jsonify({'error': 'Sem permissão'}), 403
    if request.method=='DELETE': db.session.delete(p); db.session.commit(); return jsonify({'status':'deleted'})
    data=request.get_json() or {}
    p.year=data.get('year', p.year); p.months_json=json.dumps(data.get('months', json.loads(p.months_json)))
    db.session.commit(); return jsonify(model_to_dict(p))


@app.route('/api/values', methods=['GET','POST'])
@login_required
def api_values():
    if request.method=='GET':
        # support query filters
        scope=request.args.get('scope'); indicator_id=request.args.get('indicator_id'); year=request.args.get('year'); month=request.args.get('month')
        q=Value.query
        if scope: q=q.filter_by(scope=scope)
        if indicator_id: q=q.filter_by(indicator_id=indicator_id)
        if year: q=q.filter_by(year=int(year))
        if month: q=q.filter_by(month=int(month))
        return jsonify([model_to_dict(v) for v in q.all()])
    current_user = get_current_user()
    if current_user and current_user.role == 'visualizador':
        return jsonify({'error': 'Sem permissão'}), 403
    data=request.get_json() or {}
    # create or update: if id provided update, else upsert by scope+indicator+year+month
    if data.get('id'):
        v=Value.query.get(data['id'])
        if not v: abort(404)
        v.scope=data.get('scope', v.scope); v.indicator_id=data.get('indicator_id', v.indicator_id); v.year=data.get('year', v.year); v.month=data.get('month', v.month); v.meta=data.get('meta', v.meta); v.realizado=data.get('realizado', v.realizado)
        db.session.commit(); return jsonify(model_to_dict(v))
    # upsert
    v=Value.query.filter_by(scope=data.get('scope'), indicator_id=data.get('indicator_id'), year=data.get('year'), month=data.get('month')).first()
    if v:
        v.meta=data.get('meta', v.meta); v.realizado=data.get('realizado', v.realizado); db.session.commit(); return jsonify(model_to_dict(v))
    v=Value(scope=data.get('scope'), indicator_id=data.get('indicator_id'), year=data.get('year'), month=data.get('month'), meta=data.get('meta'), realizado=data.get('realizado'))
    db.session.add(v); db.session.commit(); return jsonify(model_to_dict(v))


@app.route('/api/values/<int:vid>', methods=['GET','DELETE'])
@login_required
def api_value_item(vid):
    v=Value.query.get(vid);
    if not v: abort(404)
    if request.method=='GET': return jsonify(model_to_dict(v))
    current_user = get_current_user()
    if current_user and current_user.role == 'visualizador':
        return jsonify({'error': 'Sem permissão'}), 403
    db.session.delete(v); db.session.commit(); return jsonify({'status':'deleted'})


def seed_competencias_from_csv():
    try:
        if Competency.query.count() > 0:
            return
        csv_file = BASE_DIR / 'matriz_competencias_equipe_ti_oab_ba.csv'
        if not csv_file.exists():
            return
        import csv
        with open(csv_file, mode='r', encoding='utf-8') as f:
            reader = csv.DictReader(f, delimiter=';')
            count = 1
            for row in reader:
                tipo = (row.get('Tipo') or '').strip()
                if not tipo or tipo not in ('Função', 'Regra'):
                    continue
                comp = (row.get('Competência') or '').strip()
                if not comp:
                    continue
                
                def parse_int(val, default=3):
                    try:
                        return int(val)
                    except (ValueError, TypeError):
                        return default
                
                db.session.add(Competency(
                    id=f"comp_{count}",
                    tipo=tipo,
                    funcao=(row.get('Função') or '').strip(),
                    colaborador=(row.get('Colaborador') or '').strip(),
                    equipe=(row.get('Equipe/Domínio') or '').strip(),
                    competencia=comp,
                    categoria=(row.get('Categoria') or '').strip(),
                    conhecimento_previo=(row.get('Conhecimento prévio necessário') or '').strip(),
                    conhecimento_ambiente=(row.get('Conhecimento no ambiente OAB-BA necessário') or '').strip(),
                    obrigatoriedade=(row.get('Obrigatoriedade') or '').strip(),
                    nivel_alvo_previo=parse_int(row.get('Nível alvo prévio'), 3),
                    nivel_alvo_ambiente=parse_int(row.get('Nível alvo ambiente'), 3),
                    evidencia=(row.get('Evidência de domínio') or '').strip(),
                    observacoes=(row.get('Observações') or '').strip()
                ))
                count += 1
            db.session.commit()
    except Exception as e:
        db.session.rollback()
        print('Error seeding competencies:', e)


def check_and_migrate_db():
    import sqlite3
    conn = sqlite3.connect(SQLITE_FILE)
    cur = conn.cursor()
    try:
        cur.execute("PRAGMA table_info(indicators)")
        cols = [row[1] for row in cur.fetchall()]
        if 'fonte_dados' not in cols:
            cur.execute("ALTER TABLE indicators ADD COLUMN fonte_dados VARCHAR DEFAULT 'manual'")
        if 'glpi_metric' not in cols:
            cur.execute("ALTER TABLE indicators ADD COLUMN glpi_metric VARCHAR")
        if 'glpi_group_id' not in cols:
            cur.execute("ALTER TABLE indicators ADD COLUMN glpi_group_id VARCHAR")
        if 'glpi_user_id' not in cols:
            cur.execute("ALTER TABLE indicators ADD COLUMN glpi_user_id VARCHAR")
        conn.commit()
    except Exception as e:
        print("Migration note:", e)
    finally:
        conn.close()


# Initialize DB and seeds on application import/startup
with app.app_context():
    db.create_all()
    check_and_migrate_db()
    seed_default_user()
    migrate_from_kv()
    seed_competencias_from_csv()


if __name__ == '__main__':
    import threading
    def initial_sync():
        with app.app_context():
            sync_all_glpi_indicators_internal()
    threading.Thread(target=initial_sync, daemon=True).start()

    debug_mode = os.environ.get('FLASK_DEBUG', '0').lower() in ('1', 'true', 'yes')
    app.run(host='0.0.0.0', port=5000, debug=debug_mode)


