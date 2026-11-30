"""Consultas ao banco + aplicação das regras de calculo.py."""
from collections import defaultdict

from sqlalchemy.orm import joinedload

from . import calculo
from .models import Equipe, Indicador, Meta, Pessoa, Resultado


def equipes():
    return Equipe.query.order_by(Equipe.ordem, Equipe.nome).all()


def anos_disponiveis(ano_atual):
    anos = {ano for (ano,) in Meta.query.with_entities(Meta.ano).distinct()}
    anos.update({ano_atual, ano_atual + 1})
    return sorted(anos, reverse=True)


def metas_do_ano(ano, equipe_id=None):
    """Metas ativas (indicador ativo e, se individual, pessoa ativa)."""
    q = (Meta.query.filter(Meta.ano == ano)
         .join(Indicador).filter(Indicador.ativo.is_(True))
         .outerjoin(Pessoa, Meta.pessoa_id == Pessoa.id)
         .filter((Meta.pessoa_id.is_(None)) | (Pessoa.ativo.is_(True)))
         .options(joinedload(Meta.indicador), joinedload(Meta.pessoa), joinedload(Meta.equipe)))
    if equipe_id:
        q = q.filter((Meta.equipe_id == equipe_id) | (Pessoa.equipe_id == equipe_id))
    return q.order_by(Indicador.nome).all()


def resultados_do_ano(ano):
    q = Resultado.query.join(Meta).filter(Meta.ano == ano)
    return {(r.meta_id, r.mes): r for r in q}


def avaliacoes(ano, periodo='ano', equipe_id=None):
    """Avaliação de cada pessoa ativa + das metas coletivas de cada equipe.

    Retorna (pessoas_classificadas, coletivas_por_equipe_id).
    O ranking é sempre calculado com todos; o filtro de equipe é aplicado depois,
    para que a posição geral seja a mesma em qualquer tela.
    """
    meses = calculo.meses_do_periodo(periodo)
    metas = metas_do_ano(ano)
    res = resultados_do_ano(ano)

    por_pessoa, por_equipe = defaultdict(list), defaultdict(list)
    for m in metas:
        (por_equipe[m.equipe_id] if m.coletiva else por_pessoa[m.pessoa_id]).append(m)

    pessoas = Pessoa.query.filter_by(ativo=True).options(joinedload(Pessoa.equipe)).all()
    avs = calculo.classificar(
        [calculo.avaliar(p, por_pessoa.get(p.id, []), meses, res) for p in pessoas])
    coletivas = {eq.id: calculo.avaliar(eq, por_equipe.get(eq.id, []), meses, res)
                 for eq in equipes()}

    if equipe_id:
        avs = [a for a in avs if a.dono.equipe_id == equipe_id]
    return avs, coletivas


def resumo_equipes(avs, coletivas):
    """Uma linha por equipe para o painel."""
    linhas = []
    for eq in equipes():
        membros = [a for a in avs if a.dono.equipe_id == eq.id]
        notas = [a.nota for a in membros if a.nota is not None]
        linhas.append({
            'equipe': eq,
            'membros': len(membros),
            'media_membros': sum(notas) / len(notas) if notas else None,
            'coletiva': coletivas.get(eq.id),
        })
    return linhas


def pendencias(ano, mes):
    """Metas ativas sem realizado lançado no mês, agrupadas por equipe."""
    res = resultados_do_ano(ano)
    faltando = defaultdict(list)
    for m in metas_do_ano(ano):
        r = res.get((m.id, mes))
        if r is None or r.realizado is None:
            faltando[m.equipe_responsavel.id].append(m)
    return faltando
