"""Cadastros básicos: equipes, pessoas e indicadores.

Exclusão só é permitida para registros sem histórico; com histórico, desative
(o histórico de resultados nunca é apagado por engano).
"""
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from .. import servicos
from ..glpi.apuracao import METRICAS
from ..models import Equipe, Indicador, Meta, Pessoa, db
from ..seguranca import requer_edicao
from . import EntradaInvalida, ler_numero

bp = Blueprint('cadastros', __name__, url_prefix='/cadastros')


def _texto(campo, obrigatorio=False, rotulo=None):
    valor = (request.form.get(campo) or '').strip()
    if obrigatorio and not valor:
        raise EntradaInvalida(f'{rotulo or campo} é obrigatório')
    return valor or None


def _obter(modelo, id_):
    if id_ is None:
        return None
    return db.session.get(modelo, id_) or abort(404)


# ── Equipes ────────────────────────────────────────────────────────────────
@bp.route('/equipes')
def equipes():
    return render_template('cad_equipes.html', equipes=servicos.equipes())


@bp.route('/equipes/salvar', methods=['POST'])
@requer_edicao
def salvar_equipe():
    eq = _obter(Equipe, request.form.get('id', type=int)) or Equipe()
    try:
        eq.nome = _texto('nome', True, 'Nome')
        eq.ordem = request.form.get('ordem', type=int) or 0
    except EntradaInvalida as e:
        flash(str(e), 'erro')
        return redirect(url_for('.equipes'))
    if Equipe.query.filter(Equipe.nome == eq.nome, Equipe.id != eq.id).first():
        flash(f'Já existe uma equipe chamada "{eq.nome}".', 'erro')
        return redirect(url_for('.equipes'))
    db.session.add(eq)
    db.session.commit()
    flash(f'Equipe "{eq.nome}" salva.', 'ok')
    return redirect(url_for('.equipes'))


@bp.route('/equipes/<int:id_>/excluir', methods=['POST'])
@requer_edicao
def excluir_equipe(id_):
    eq = _obter(Equipe, id_)
    if eq.pessoas or Meta.query.filter_by(equipe_id=eq.id).first():
        flash('A equipe tem pessoas ou metas. Mova as pessoas e remova as metas antes.', 'erro')
    else:
        Indicador.query.filter_by(equipe_id=eq.id).update({'equipe_id': None})
        db.session.delete(eq)
        db.session.commit()
        flash(f'Equipe "{eq.nome}" excluída.', 'ok')
    return redirect(url_for('.equipes'))


# ── Pessoas ────────────────────────────────────────────────────────────────
@bp.route('/pessoas')
def pessoas():
    lista = Pessoa.query.join(Equipe).order_by(Pessoa.ativo.desc(), Equipe.ordem, Pessoa.nome).all()
    return render_template('cad_pessoas.html', pessoas=lista, equipes=servicos.equipes())


@bp.route('/pessoas/salvar', methods=['POST'])
@requer_edicao
def salvar_pessoa():
    p = _obter(Pessoa, request.form.get('id', type=int)) or Pessoa()
    equipe = db.session.get(Equipe, request.form.get('equipe_id', type=int) or 0)
    try:
        p.nome = _texto('nome', True, 'Nome')
        p.cargo = _texto('cargo')
        if not equipe:
            raise EntradaInvalida('Equipe é obrigatória')
    except EntradaInvalida as e:
        flash(str(e), 'erro')
        return redirect(url_for('.pessoas'))
    mudou_equipe = p.id is not None and p.equipe_id != equipe.id
    p.equipe_id = equipe.id
    p.ativo = bool(request.form.get('ativo'))
    db.session.add(p)
    db.session.commit()
    flash(f'"{p.nome}" salvo(a).', 'ok')
    if mudou_equipe:
        flash('A equipe mudou: revise as metas individuais desta pessoa, que continuam as mesmas.', 'aviso')
    return redirect(url_for('.pessoas'))


@bp.route('/pessoas/<int:id_>/excluir', methods=['POST'])
@requer_edicao
def excluir_pessoa(id_):
    p = _obter(Pessoa, id_)
    if p.metas:
        flash(f'"{p.nome}" tem metas cadastradas. Desative em vez de excluir, para manter o histórico.', 'erro')
    else:
        db.session.delete(p)
        db.session.commit()
        flash(f'"{p.nome}" excluído(a).', 'ok')
    return redirect(url_for('.pessoas'))


# ── Indicadores ────────────────────────────────────────────────────────────
@bp.route('/indicadores')
def indicadores():
    lista = Indicador.query.order_by(Indicador.ativo.desc(), Indicador.nome).all()
    lista.sort(key=lambda i: (not i.ativo, i.equipe.ordem if i.equipe else 999, i.nome))
    return render_template('cad_indicadores.html', indicadores=lista, equipes=servicos.equipes(),
                           sentidos=Indicador.SENTIDOS, metricas_glpi=METRICAS)


@bp.route('/indicadores/salvar', methods=['POST'])
@requer_edicao
def salvar_indicador():
    ind = _obter(Indicador, request.form.get('id', type=int)) or Indicador()
    try:
        ind.nome = _texto('nome', True, 'Nome')
        ind.unidade = _texto('unidade') or 'un'
        ind.sentido = request.form.get('sentido') if request.form.get('sentido') in Indicador.SENTIDOS else 'maior'
        ind.tolerancia = ler_numero(request.form.get('tolerancia')) or 0.0
        ind.descricao = _texto('descricao')
    except EntradaInvalida as e:
        flash(str(e), 'erro')
        return redirect(url_for('.indicadores'))
    ind.equipe_id = request.form.get('equipe_id', type=int) or None
    metrica = request.form.get('metrica_glpi') or None
    ind.metrica_glpi = metrica if metrica in METRICAS else None
    ind.ativo = bool(request.form.get('ativo'))
    db.session.add(ind)
    db.session.commit()
    flash(f'Indicador "{ind.nome}" salvo.', 'ok')
    return redirect(url_for('.indicadores'))


@bp.route('/indicadores/<int:id_>/excluir', methods=['POST'])
@requer_edicao
def excluir_indicador(id_):
    ind = _obter(Indicador, id_)
    if ind.metas:
        flash(f'"{ind.nome}" está em uso em {len(ind.metas)} meta(s). Desative em vez de excluir.', 'erro')
    else:
        db.session.delete(ind)
        db.session.commit()
        flash(f'Indicador "{ind.nome}" excluído.', 'ok')
    return redirect(url_for('.indicadores'))
