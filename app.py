from flask import Flask, render_template, request, jsonify, send_file, abort
from flask_sqlalchemy import SQLAlchemy
import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).parent
# Use /app/data in Docker, otherwise use workspace directory
DATA_DIR = Path(os.environ.get('DATA_DIR', BASE_DIR / 'data'))
DATA_DIR.mkdir(exist_ok=True, parents=True)
SQLITE_FILE = DATA_DIR / 'metas.db'

app = Flask(__name__, template_folder=str(BASE_DIR / 'templates'))
app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{SQLITE_FILE}'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['JSON_SORT_KEYS'] = False

db = SQLAlchemy(app)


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


@app.route('/')
def index():
    return render_template('index.html')


def export_full_db_json():
    # build JSON structure compatible with original client
    res = {'indicadores': [], 'periodos': [], 'valores': {}, 'pessoas': []}
    for ind in Indicator.query.all():
        res['indicadores'].append({
            'id': ind.id, 'team': ind.team, 'nome': ind.nome, 'unidade': ind.unidade, 'sentido': ind.sentido,
            'metaPadrao': ind.metaPadrao, 'tolerancia': ind.tolerancia, 'ativo': ind.ativo, 'escopo': ind.escopo
        })
    for p in Period.query.all():
        res['periodos'].append({'year': p.year, 'months': json.loads(p.months_json)})
    for person in Person.query.all():
        res['pessoas'].append({'id': person.id, 'nome': person.nome, 'team': person.team, 'ativo': person.ativo, 'cor': person.cor, 'cargo': person.cargo})
    for v in Value.query.all():
        key = f"{v.scope}|{v.indicator_id}|{v.year}|{v.month}"
        res['valores'][key] = {'meta': v.meta, 'realizado': v.realizado}
    return res


@app.route('/api/db', methods=['GET', 'POST'])
def api_db():
    if request.method == 'GET':
        return jsonify(export_full_db_json())
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400, 'JSON esperado')
    # replace relational content from provided JSON
    try:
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
            db.session.add(Indicator(id=ind.get('id'), team=ind.get('team'), nome=ind.get('nome'), unidade=ind.get('unidade'), sentido=ind.get('sentido'), metaPadrao=ind.get('metaPadrao'), tolerancia=ind.get('tolerancia'), ativo=ind.get('ativo', True), escopo=ind.get('escopo')))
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
        db.session.commit()
        return jsonify({'status': 'ok'})
    except Exception as e:
        db.session.rollback()
        abort(500, str(e))


@app.route('/api/export')
def api_export():
    data = export_full_db_json()
    path = BASE_DIR / 'export.json'
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
    return send_file(path, as_attachment=True, download_name='metas_ti_export.json')


@app.route('/api/import', methods=['POST'])
def api_import():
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
        return {'id': obj.id, 'team': obj.team, 'nome': obj.nome, 'unidade': obj.unidade, 'sentido': obj.sentido, 'metaPadrao': obj.metaPadrao, 'tolerancia': obj.tolerancia, 'ativo': obj.ativo, 'escopo': obj.escopo}
    if isinstance(obj, Period):
        return {'id': obj.id, 'year': obj.year, 'months': json.loads(obj.months_json)}
    if isinstance(obj, Value):
        return {'id': obj.id, 'scope': obj.scope, 'indicator_id': obj.indicator_id, 'year': obj.year, 'month': obj.month, 'meta': obj.meta, 'realizado': obj.realizado}
    return {}


@app.route('/api/teams', methods=['GET','POST'])
def api_teams():
    if request.method=='GET':
        return jsonify([model_to_dict(t) for t in Team.query.all()])
    data=request.get_json() or {}
    t=Team(id=data.get('id') or f'team_{int(db.session.query(Team).count())+1}', name=data.get('name') or data.get('nome') or 'Unnamed')
    db.session.add(t); db.session.commit()
    return jsonify(model_to_dict(t))


@app.route('/api/teams/<tid>', methods=['GET','PUT','DELETE'])
def api_team_item(tid):
    t=Team.query.get(tid)
    if not t:
        abort(404)
    if request.method=='GET':
        return jsonify(model_to_dict(t))
    if request.method=='DELETE':
        db.session.delete(t); db.session.commit(); return jsonify({'status':'deleted'})
    # PUT
    data=request.get_json() or {}
    t.name=data.get('name', t.name)
    db.session.commit()
    return jsonify(model_to_dict(t))


@app.route('/api/people', methods=['GET','POST'])
def api_people():
    if request.method=='GET':
        return jsonify([model_to_dict(p) for p in Person.query.all()])
    data=request.get_json() or {}
    p=Person(id=data.get('id') or f'p_{int(db.session.query(Person).count())+1}', nome=data.get('nome') or 'Novo', team=data.get('team'), ativo=data.get('ativo', True), cor=data.get('cor'), cargo=data.get('cargo'))
    db.session.add(p); db.session.commit(); return jsonify(model_to_dict(p))


@app.route('/api/people/<pid>', methods=['GET','PUT','DELETE'])
def api_person_item(pid):
    p=Person.query.get(pid)
    if not p: abort(404)
    if request.method=='GET': return jsonify(model_to_dict(p))
    if request.method=='DELETE': db.session.delete(p); db.session.commit(); return jsonify({'status':'deleted'})
    data=request.get_json() or {}
    p.nome=data.get('nome', p.nome); p.team=data.get('team', p.team); p.ativo=data.get('ativo', p.ativo); p.cor=data.get('cor', p.cor); p.cargo=data.get('cargo', p.cargo)
    db.session.commit(); return jsonify(model_to_dict(p))


@app.route('/api/indicators', methods=['GET','POST'])
def api_indicators():
    if request.method=='GET': return jsonify([model_to_dict(i) for i in Indicator.query.all()])
    data=request.get_json() or {}
    ind=Indicator(id=data.get('id') or f'ind_{int(db.session.query(Indicator).count())+1}', team=data.get('team'), nome=data.get('nome') or 'Novo', unidade=data.get('unidade') or 'un', sentido=data.get('sentido') or 'maior', metaPadrao=data.get('metaPadrao') or 0, tolerancia=data.get('tolerancia') or 0, ativo=data.get('ativo', True), escopo=data.get('escopo') or 'equipe')
    db.session.add(ind); db.session.commit(); return jsonify(model_to_dict(ind))


@app.route('/api/indicators/<iid>', methods=['GET','PUT','DELETE'])
def api_indicator_item(iid):
    ind=Indicator.query.get(iid)
    if not ind: abort(404)
    if request.method=='GET': return jsonify(model_to_dict(ind))
    if request.method=='DELETE': db.session.delete(ind); db.session.commit(); return jsonify({'status':'deleted'})
    data=request.get_json() or {}
    ind.nome=data.get('nome', ind.nome); ind.team=data.get('team', ind.team); ind.unidade=data.get('unidade', ind.unidade); ind.sentido=data.get('sentido', ind.sentido); ind.metaPadrao=data.get('metaPadrao', ind.metaPadrao); ind.tolerancia=data.get('tolerancia', ind.tolerancia); ind.ativo=data.get('ativo', ind.ativo); ind.escopo=data.get('escopo', ind.escopo)
    db.session.commit(); return jsonify(model_to_dict(ind))


@app.route('/api/periods', methods=['GET','POST'])
def api_periods():
    if request.method=='GET': return jsonify([model_to_dict(p) for p in Period.query.all()])
    data=request.get_json() or {}
    months=data.get('months') or []
    p=Period(year=data.get('year'), months_json=json.dumps(months))
    db.session.add(p); db.session.commit(); return jsonify(model_to_dict(p))


@app.route('/api/periods/<int:pid>', methods=['GET','PUT','DELETE'])
def api_period_item(pid):
    p=Period.query.get(pid);
    if not p: abort(404)
    if request.method=='GET': return jsonify(model_to_dict(p))
    if request.method=='DELETE': db.session.delete(p); db.session.commit(); return jsonify({'status':'deleted'})
    data=request.get_json() or {}
    p.year=data.get('year', p.year); p.months_json=json.dumps(data.get('months', json.loads(p.months_json)))
    db.session.commit(); return jsonify(model_to_dict(p))


@app.route('/api/values', methods=['GET','POST'])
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
def api_value_item(vid):
    v=Value.query.get(vid);
    if not v: abort(404)
    if request.method=='GET': return jsonify(model_to_dict(v))
    db.session.delete(v); db.session.commit(); return jsonify({'status':'deleted'})


if __name__ == '__main__':
    # ensure DB and tables within app context
    with app.app_context():
        db.create_all()
        # try migrating from old kv structure if present
        migrate_from_kv()
    
    # Read debug mode from environment
    debug_mode = os.environ.get('FLASK_DEBUG', '0').lower() in ('1', 'true', 'yes')
    app.run(host='0.0.0.0', port=5000, debug=debug_mode)
