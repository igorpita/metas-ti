"""Telas de consulta: painel, ranking e book do colaborador."""
from datetime import date

from flask import Blueprint, abort, render_template, request

from .. import calculo, servicos
from ..models import Pessoa, db
from . import ano_atual, filtros_da_tela

bp = Blueprint('paineis', __name__)


@bp.route('/')
def painel():
    ano, periodo, _ = filtros_da_tela()
    avs, coletivas = servicos.avaliacoes(ano, periodo)
    ano_f, mes_f = calculo.ultimo_mes_fechado()
    mes_pend = mes_f if ano == ano_f else 12
    pend = servicos.pendencias(ano, mes_pend)

    alertas = []
    for a in avs:
        for am in a.metas:
            if am.status == 'abaixo':
                alertas.append((a.dono, am))
    alertas.sort(key=lambda x: x[1].nota)

    return render_template(
        'painel.html', ano=ano, periodo=periodo, anos=servicos.anos_disponiveis(ano_atual()),
        equipes=servicos.resumo_equipes(avs, coletivas),
        ranking=[a for a in avs if a.elegivel][:5], alertas=alertas[:10],
        pendencias=pend, mes_pend=mes_pend, total_pend=sum(len(v) for v in pend.values()),
        sem_metas=not servicos.metas_do_ano(ano))


@bp.route('/ranking')
def ranking():
    ano, periodo, equipe_id = filtros_da_tela()
    todas, _ = servicos.avaliacoes(ano, periodo)
    avs = [a for a in todas if not equipe_id or a.dono.equipe_id == equipe_id]
    return render_template(
        'ranking.html', ano=ano, periodo=periodo, equipe_id=equipe_id,
        anos=servicos.anos_disponiveis(ano_atual()), lista_equipes=servicos.equipes(),
        ranqueados=[a for a in avs if a.elegivel], fora=[a for a in avs if not a.elegivel],
        total_geral=sum(1 for a in todas if a.elegivel))


def _dados_book(avs_todas, coletivas, pessoa_ids):
    total = len([a for a in avs_todas if a.elegivel])
    por_equipe = {}
    for a in avs_todas:
        if a.elegivel:
            por_equipe[a.dono.equipe_id] = por_equipe.get(a.dono.equipe_id, 0) + 1
    livros = []
    for a in avs_todas:
        if a.dono.id in pessoa_ids:
            livros.append({'av': a, 'total': total,
                           'total_equipe': por_equipe.get(a.dono.equipe_id, 0),
                           'coletiva': coletivas.get(a.dono.equipe_id)})
    livros.sort(key=lambda x: (x['av'].dono.equipe.ordem, x['av'].dono.nome))
    return livros


@bp.route('/book/<int:pessoa_id>')
def book(pessoa_id):
    pessoa = db.session.get(Pessoa, pessoa_id) or abort(404)
    ano, periodo, _ = filtros_da_tela()
    avs, coletivas = servicos.avaliacoes(ano, periodo)
    livros = _dados_book(avs, coletivas, {pessoa.id})
    if not livros:  # pessoa inativa: avalia mesmo assim, sem posição
        res = servicos.resultados_do_ano(ano)
        metas = [m for m in servicos.metas_do_ano(ano) if m.pessoa_id == pessoa.id]
        av = calculo.avaliar(pessoa, metas, calculo.meses_do_periodo(periodo), res)
        livros = [{'av': av, 'total': 0, 'total_equipe': 0, 'coletiva': coletivas.get(pessoa.equipe_id)}]
    return render_template('book.html', livros=livros, ano=ano, periodo=periodo, hoje=date.today(),
                           lista_equipes=servicos.equipes(), equipe_id=pessoa.equipe_id, pessoa_id=pessoa.id,
                           lista_pessoas=_pessoas_com_book(avs, pessoa.equipe_id))


def _pessoas_com_book(avs, equipe_id):
    return sorted((a.dono for a in avs if a.metas and (not equipe_id or a.dono.equipe_id == equipe_id)),
                  key=lambda p: p.nome)


@bp.route('/books')
def books():
    ano, periodo, equipe_id = filtros_da_tela()
    avs, coletivas = servicos.avaliacoes(ano, periodo)
    pessoas = _pessoas_com_book(avs, equipe_id)
    pessoa_id = request.args.get('pessoa', type=int)
    if pessoa_id not in {p.id for p in pessoas}:   # trocou de equipe: volta para "todos"
        pessoa_id = None
    ids = {pessoa_id} if pessoa_id else {p.id for p in pessoas}
    return render_template('book.html', livros=_dados_book(avs, coletivas, ids),
                           ano=ano, periodo=periodo, hoje=date.today(),
                           lista_equipes=servicos.equipes(), equipe_id=equipe_id,
                           lista_pessoas=pessoas, pessoa_id=pessoa_id)
