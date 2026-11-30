"""Definição das metas do ano: o que cada pessoa (ou equipe) precisa atingir, e com que peso."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import calculo, servicos, sugestao
from ..models import Equipe, Indicador, Meta, Pessoa, db
from ..seguranca import requer_edicao
from . import EntradaInvalida, ano_atual, ler_numero

bp = Blueprint('metas', __name__, url_prefix='/metas')


def _parametros():
    ano = request.values.get('ano', type=int) or ano_atual()
    equipes = servicos.equipes()
    equipe_id = request.values.get('equipe', type=int) or (equipes[0].id if equipes else None)
    return ano, equipe_id, equipes


def _metas_da_equipe(ano, equipe_id):
    return (Meta.query.filter_by(ano=ano).outerjoin(Pessoa, Meta.pessoa_id == Pessoa.id)
            .filter((Meta.equipe_id == equipe_id) | (Pessoa.equipe_id == equipe_id)).all())


def _chave(meta):
    return (meta.indicador, 'equipe', meta.equipe_id) if meta.coletiva else (meta.indicador, 'pessoa', meta.pessoa_id)


def _param_pct(nome, padrao):
    v = request.values.get(nome, type=float)
    return padrao if v is None else max(0.0, min(v, 200.0))


def _voltar(ano, equipe_id):
    return redirect(url_for('.lista', ano=ano, equipe=equipe_id))


@bp.route('/')
def lista():
    ano, equipe_id, equipes = _parametros()
    equipe = db.session.get(Equipe, equipe_id) if equipe_id else None
    metas = _metas_da_equipe(ano, equipe_id)

    blocos = []  # [(titulo, pessoa|None, [metas])]
    if equipe:
        blocos.append((f'Metas coletivas — {equipe.nome}', None,
                       sorted([m for m in metas if m.coletiva], key=lambda m: m.indicador.nome)))
        for p in equipe.pessoas:
            blocos.append((p.nome, p, sorted([m for m in metas if m.pessoa_id == p.id],
                                              key=lambda m: m.indicador.nome)))

    indicadores = Indicador.query.filter_by(ativo=True).order_by(Indicador.nome).all()
    # Indicadores da própria equipe primeiro.
    indicadores.sort(key=lambda i: (i.equipe_id != equipe_id, i.nome))
    tem_ano_anterior = Meta.query.filter_by(ano=ano - 1).first() is not None

    return render_template('metas.html', ano=ano, equipe=equipe, equipe_id=equipe_id,
                           equipes=equipes, blocos=blocos, indicadores=indicadores,
                           vazio=not metas, tem_ano_anterior=tem_ano_anterior,
                           anos=servicos.anos_disponiveis(ano_atual()),
                           meses_base=sugestao.meses_base(sugestao.MESES_PADRAO),
                           desafio=sugestao.DESAFIO_PADRAO, fecha=sugestao.FECHA_PADRAO)


@bp.route('/salvar', methods=['POST'])
@requer_edicao
def salvar():
    ano, equipe_id, _ = _parametros()
    ids = request.form.getlist('meta_id', type=int)
    removidas = alteradas = 0
    erros = []
    for meta in Meta.query.filter(Meta.id.in_(ids)).all():
        if request.form.get(f'remover-{meta.id}'):
            db.session.delete(meta)
            removidas += 1
            continue
        try:
            alvo = ler_numero(request.form.get(f'alvo-{meta.id}'), obrigatorio=True)
            peso = ler_numero(request.form.get(f'peso-{meta.id}'), obrigatorio=True)
        except EntradaInvalida as e:
            erros.append(f'{meta.indicador.nome} / {meta.responsavel_nome}: {e}')
            continue
        if peso < 0:
            erros.append(f'{meta.indicador.nome} / {meta.responsavel_nome}: peso não pode ser negativo')
            continue
        if (meta.alvo, meta.peso) != (alvo, peso):
            meta.alvo, meta.peso = alvo, peso
            alteradas += 1
    if erros:
        db.session.rollback()
        for e in erros:
            flash(e, 'erro')
        flash('Nada foi salvo.', 'erro')
    else:
        db.session.commit()
        flash(f'{alteradas} meta(s) alterada(s), {removidas} removida(s).', 'ok')
    return _voltar(ano, equipe_id)


@bp.route('/nova', methods=['POST'])
@requer_edicao
def nova():
    ano, equipe_id, _ = _parametros()
    indicador = db.session.get(Indicador, request.form.get('indicador_id', type=int))
    destino = request.form.get('destino', '')
    pelo_historico = bool(request.form.get('pelo_historico'))
    try:
        alvo = ler_numero(request.form.get('alvo'), obrigatorio=not pelo_historico)
        peso = ler_numero(request.form.get('peso')) or 1.0
    except EntradaInvalida as e:
        flash(f'Meta não criada: {e}.', 'erro')
        return _voltar(ano, equipe_id)
    equipe = db.session.get(Equipe, equipe_id)
    if not indicador or not equipe:
        flash('Escolha o indicador.', 'erro')
        return _voltar(ano, equipe_id)

    if destino == 'equipe':
        alvos = [dict(equipe_id=equipe.id)]
    elif destino == 'todos':
        alvos = [dict(pessoa_id=p.id) for p in equipe.pessoas if p.ativo]
    else:
        pessoa = db.session.get(Pessoa, int(destino)) if destino.isdigit() else None
        alvos = [dict(pessoa_id=pessoa.id)] if pessoa else []

    sugeridos, aviso = {}, None
    if pelo_historico:
        chaves = [(indicador, 'equipe' if 'equipe_id' in c else 'pessoa', next(iter(c.values()))) for c in alvos]
        sugeridos, aviso = sugestao.sugerir(chaves, sugestao.meses_base(sugestao.MESES_PADRAO))

    criadas = ja_existiam = 0
    sem_historico = []
    for chave in alvos:
        if Meta.query.filter_by(ano=ano, indicador_id=indicador.id, **chave).first():
            ja_existiam += 1
            continue
        alvo_meta = alvo
        if pelo_historico:
            tipo = 'equipe' if 'equipe_id' in chave else 'pessoa'
            sugerido = sugeridos[(indicador.id, tipo, next(iter(chave.values())))][0]
            if sugerido is not None:
                alvo_meta = sugerido
            elif alvo is None:
                sem_historico.append(chave)
                continue
        db.session.add(Meta(ano=ano, indicador_id=indicador.id, alvo=alvo_meta, peso=peso, **chave))
        criadas += 1
    db.session.commit()
    msg = f'{criadas} meta(s) criada(s) para "{indicador.nome}".'
    if pelo_historico:
        msg += ' Alvos pela média dos últimos meses + desafio.'
    if ja_existiam:
        msg += f' {ja_existiam} já existia(m) e não foi(ram) alterada(s).'
    if sem_historico:
        msg += f' {len(sem_historico)} sem histórico e sem alvo informado: não criada(s).'
    if aviso:
        flash(aviso, 'aviso')
    flash(msg, 'ok' if criadas else 'erro')
    return _voltar(ano, equipe_id)


@bp.route('/copiar', methods=['POST'])
@requer_edicao
def copiar():
    """Copia as metas de (ano - 1) para o ano, só para a equipe selecionada."""
    ano, equipe_id, _ = _parametros()
    anteriores = (Meta.query.filter_by(ano=ano - 1).outerjoin(Pessoa, Meta.pessoa_id == Pessoa.id)
                  .filter((Meta.equipe_id == equipe_id) |
                          ((Pessoa.equipe_id == equipe_id) & Pessoa.ativo.is_(True))).all())
    criadas = 0
    for m in anteriores:
        chave = dict(ano=ano, indicador_id=m.indicador_id, pessoa_id=m.pessoa_id, equipe_id=m.equipe_id)
        if not Meta.query.filter_by(**chave).first():
            db.session.add(Meta(alvo=m.alvo, peso=m.peso, **chave))
            criadas += 1
    db.session.commit()
    flash(f'{criadas} meta(s) copiada(s) de {ano - 1}.', 'ok')
    return _voltar(ano, equipe_id)


@bp.route('/sugerir', methods=['GET', 'POST'])
def sugerir():
    """Alvos sugeridos = média dos últimos meses + desafio, para revisar e aplicar."""
    ano, equipe_id, equipes = _parametros()
    if request.method == 'POST':
        if not g.usuario.pode_editar:
            abort(403)
        alteradas, erros = 0, []
        for meta_id in request.form.getlist('aplicar', type=int):
            meta = db.session.get(Meta, meta_id)
            if not meta or meta.ano != ano:
                continue
            try:
                meta.alvo = ler_numero(request.form.get(f'alvo-{meta_id}'), obrigatorio=True)
                alteradas += 1
            except EntradaInvalida as e:
                erros.append(f'{meta.indicador.nome} / {meta.responsavel_nome}: {e}')
        if erros:
            db.session.rollback()
            for e in erros:
                flash(e, 'erro')
            flash('Nada foi salvo.', 'erro')
        else:
            db.session.commit()
            flash(f'{alteradas} alvo(s) atualizado(s).', 'ok' if alteradas else 'aviso')
        return _voltar(ano, equipe_id)

    n = request.args.get('meses', type=int) or sugestao.MESES_PADRAO
    n = max(1, min(n, 12))
    desafio = _param_pct('desafio', sugestao.DESAFIO_PADRAO)
    fecha = _param_pct('fecha', sugestao.FECHA_PADRAO)
    meses = sugestao.meses_base(n)
    equipe = db.session.get(Equipe, equipe_id) if equipe_id else None
    metas = sorted(_metas_da_equipe(ano, equipe_id),
                   key=lambda m: (not m.coletiva, m.responsavel_nome, m.indicador.nome))
    sugeridos, aviso = sugestao.sugerir([_chave(m) for m in metas], meses, desafio, fecha)
    linhas = []
    for m in metas:
        ind, tipo, dono = _chave(m)
        alvo, med, vals = sugeridos[(ind.id, tipo, dono)]
        fontes = {f for _, f in vals.values()}
        linhas.append({'meta': m, 'alvo': alvo, 'media': med, 'vals': vals,
                       'fonte': ' + '.join(sorted(fontes)) if fontes else '',
                       'muda': alvo is not None and abs(alvo - m.alvo) > 0.05})
    return render_template('metas_sugerir.html', ano=ano, equipe=equipe, equipe_id=equipe_id, equipes=equipes,
                           anos=servicos.anos_disponiveis(ano_atual()), linhas=linhas, meses=meses, n=n,
                           desafio=desafio, fecha=fecha, aviso=aviso, MESES=calculo.MESES)
