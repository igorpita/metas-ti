"""Lançamento mensal de resultados: uma grade por equipe e mês."""
from itertools import groupby

from flask import Blueprint, flash, redirect, render_template, request, url_for

from .. import calculo, servicos
from ..models import Resultado, db
from ..seguranca import requer_edicao
from . import EntradaInvalida, ano_atual, ler_numero

bp = Blueprint('lancamentos', __name__, url_prefix='/lancamentos')


def _parametros():
    ano_f, mes_f = calculo.ultimo_mes_fechado()
    ano = request.values.get('ano', type=int) or ano_f
    mes = request.values.get('mes', type=int) or mes_f
    mes = min(max(mes, 1), 12)
    equipes = servicos.equipes()
    equipe_id = request.values.get('equipe', type=int) or (equipes[0].id if equipes else None)
    return ano, mes, equipe_id, equipes


@bp.route('/', methods=['GET'])
def grade():
    return _renderizar(*_parametros())


def _renderizar(ano, mes, equipe_id, equipes, enviado=None):
    metas = servicos.metas_do_ano(ano, equipe_id) if equipe_id else []
    res = servicos.resultados_do_ano(ano)

    linhas = []
    for m in metas:
        r = res.get((m.id, mes))
        linhas.append({'meta': m,
                       'realizado': r.realizado if r else None,
                       'alvo_mes': r.alvo_mes if r else None})
    # Agrupa por indicador; dentro do grupo, a meta coletiva vem primeiro.
    linhas.sort(key=lambda l: (l['meta'].indicador.nome, not l['meta'].coletiva,
                               l['meta'].pessoa.nome if l['meta'].pessoa else ''))
    grupos = [(ind, list(itens)) for ind, itens in groupby(linhas, key=lambda l: l['meta'].indicador)]
    pendentes = sum(1 for l in linhas if l['realizado'] is None)

    return render_template('lancamentos.html', ano=ano, mes=mes, equipe_id=equipe_id,
                           equipes=equipes, grupos=grupos, pendentes=pendentes, enviado=enviado,
                           total=len(linhas), anos=servicos.anos_disponiveis(ano_atual()))


@bp.route('/', methods=['POST'])
@requer_edicao
def salvar():
    ano, mes, equipe_id, equipes = _parametros()
    metas = {m.id: m for m in servicos.metas_do_ano(ano, equipe_id)}
    existentes = {r.meta_id: r for r in Resultado.query.filter(
        Resultado.meta_id.in_(metas), Resultado.mes == mes)}

    erros, alterados = [], 0
    for meta_id, meta in metas.items():
        if f'r-{meta_id}' not in request.form:
            continue
        try:
            realizado = ler_numero(request.form.get(f'r-{meta_id}'))
            alvo_mes = ler_numero(request.form.get(f'a-{meta_id}'))
        except EntradaInvalida as e:
            erros.append(f'{meta.indicador.nome} / {meta.responsavel_nome}: {e}')
            continue
        if alvo_mes is not None and alvo_mes == meta.alvo:
            alvo_mes = None  # igual ao alvo anual: não precisa sobrescrever

        r = existentes.get(meta_id)
        if realizado is None and alvo_mes is None:
            if r:
                db.session.delete(r)
                alterados += 1
            continue
        if r is None:
            r = Resultado(meta_id=meta_id, mes=mes)
            db.session.add(r)
        if (r.realizado, r.alvo_mes) != (realizado, alvo_mes):
            r.realizado, r.alvo_mes = realizado, alvo_mes
            alterados += 1

    if erros:
        db.session.rollback()
        for e in erros:
            flash(e, 'erro')
        flash('Nada foi salvo. Corrija os valores destacados e salve de novo.', 'erro')
        return _renderizar(ano, mes, equipe_id, equipes, enviado=request.form), 400
    db.session.commit()
    flash(f'{alterados} lançamento(s) salvo(s) — {calculo.MESES_EXTENSO[mes - 1]}/{ano}.', 'ok')
    return redirect(url_for('.grade', ano=ano, mes=mes, equipe=equipe_id))
