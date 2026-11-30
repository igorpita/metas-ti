"""Apuração pelo GLPI: calcula as métricas por pessoa/equipe/mês, mostra os chamados de cada número
e permite aplicar os valores nos lançamentos."""
from collections import Counter

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import calculo, glpi, servicos
from ..glpi.apuracao import METRICAS
from ..models import Equipe, Meta, Pessoa, Resultado, db
from ..seguranca import requer_edicao
from . import EntradaInvalida, ano_atual, ler_numero

bp = Blueprint('glpi', __name__, url_prefix='/glpi')


def _filtros():
    ano_f, mes_f = calculo.ultimo_mes_fechado()
    ano = request.values.get('ano', type=int) or ano_f
    periodo = request.values.get('periodo') or f'M{mes_f}'
    if periodo not in calculo.PERIODOS:
        periodo = f'M{mes_f}'
    return ano, periodo, request.values.get('equipe', type=int)


def _nomes_glpi(fonte):
    try:
        return {u['id']: u['nome'] for u in fonte.usuarios()}
    except glpi.GLPIIndisponivel:
        return {}


@bp.route('/')
def apuracao():
    ano, periodo, equipe_id = _filtros()
    meses = calculo.meses_do_periodo(periodo)
    fonte = glpi.fonte()
    contexto = dict(ano=ano, periodo=periodo, equipe_id=equipe_id, metricas=METRICAS,
                    anos=servicos.anos_disponiveis(ano_atual()), lista_equipes=servicos.equipes(),
                    configurada=fonte.configurada,
                    entidades=getattr(fonte, 'cfg', {}).get('entidades', ()))
    if not fonte.configurada:
        return render_template('glpi.html', **contexto)
    try:
        dados = fonte.carregar(ano, meses)
    except glpi.GLPIIndisponivel as e:
        return render_template('glpi.html', erro=str(e), **contexto)

    equipes = servicos.equipes()
    esc = glpi.escopos(equipes)
    visiveis = [e for e in equipes if not equipe_id or e.id == equipe_id]

    # 1) Sugestões para as metas cujo indicador é apurado pelo GLPI.
    res = servicos.resultados_do_ano(ano)
    sugestoes = []
    for meta in servicos.metas_do_ano(ano, equipe_id):
        chave = meta.indicador.metrica_glpi
        if chave not in METRICAS:
            continue
        for mes in meses:
            ap = glpi.apurar(chave, dados, ano, mes, glpi.escopo_da_meta(meta, esc))
            r = res.get((meta.id, mes))
            atual = r.realizado if r else None
            sugestoes.append({'meta': meta, 'mes': mes, 'ap': ap, 'atual': atual,
                              'difere': ap.valor is not None and (atual is None or abs(ap.valor - atual) > 0.05)})

    # 2) Todas as métricas, por equipe e por pessoa, consolidadas no período.
    def linha(tipo, obj):
        e = esc[(tipo, obj.id)]
        valores = {}
        for k in METRICAS:
            aps = [glpi.apurar(k, dados, ano, m, e) for m in meses]
            valores[k] = (glpi.consolidar(k, aps), aps[0].observacao if all(a.valor is None for a in aps) else '')
        return {'tipo': tipo, 'obj': obj, 'valores': valores,
                'vinculado': bool(e.usuario) if tipo == 'pessoa' else bool(e.membros or e.grupos)}

    blocos = [(e, linha('equipe', e), [linha('pessoa', p) for p in e.pessoas if p.ativo]) for e in visiveis]

    # 3) Conferência: o que ficou fora das métricas.
    no_periodo = [c for c in dados.solucionados if c.solucao and c.solucao.month in meses]
    vinculados = {p.glpi_usuario_id for p in Pessoa.query.filter(Pessoa.glpi_usuario_id.isnot(None))}
    sem_vinculo = Counter(c.autor_solucao for c in no_periodo
                          if not c.indevido and c.autor_solucao not in vinculados)
    nomes = _nomes_glpi(fonte) if sem_vinculo else {}

    return render_template(
        'glpi.html', dados=dados, sugestoes=sugestoes, blocos=blocos, meses=meses,
        total_periodo=len(no_periodo), indevidos=sum(1 for c in no_periodo if c.indevido),
        sem_vinculo=[(nomes.get(uid, f'usuário {uid}') if uid else 'sem solução registrada', uid, n)
                     for uid, n in sem_vinculo.most_common()],
        **contexto)


@bp.route('/aplicar', methods=['POST'])
@requer_edicao
def aplicar():
    ano, periodo, equipe_id = _filtros()
    aplicados = 0
    for chave in request.form.getlist('aplicar'):
        try:
            meta_id, mes = (int(x) for x in chave.split('-'))
            valor = ler_numero(request.form.get(f'valor-{chave}'), obrigatorio=True)
        except (ValueError, EntradaInvalida):
            continue
        meta = db.session.get(Meta, meta_id)
        if not meta or meta.ano != ano or not 1 <= mes <= 12:
            continue
        r = Resultado.query.filter_by(meta_id=meta_id, mes=mes).first()
        if r is None:
            r = Resultado(meta_id=meta_id, mes=mes)
            db.session.add(r)
        r.realizado = valor
        aplicados += 1
    db.session.commit()
    flash(f'{aplicados} resultado(s) do GLPI aplicado(s) nos lançamentos.', 'ok' if aplicados else 'aviso')
    return redirect(url_for('.apuracao', ano=ano, periodo=periodo, equipe=equipe_id))


@bp.route('/recarregar', methods=['POST'])
def recarregar():
    glpi.fonte().limpar_cache()
    ano, periodo, equipe_id = _filtros()
    return redirect(url_for('.apuracao', ano=ano, periodo=periodo, equipe=equipe_id))


@bp.route('/chamados')
def chamados():
    """Lista os chamados por trás de um número (conferência)."""
    ano, periodo, _ = _filtros()
    chave = request.args.get('metrica')
    tipo = request.args.get('tipo')
    id_ = request.args.get('id', type=int)
    if chave not in METRICAS or tipo not in ('pessoa', 'equipe'):
        abort(404)
    dono = db.session.get(Pessoa if tipo == 'pessoa' else Equipe, id_) or abort(404)
    fonte = glpi.fonte()
    try:
        dados = fonte.carregar(ano, calculo.meses_do_periodo(periodo))
    except glpi.GLPIIndisponivel as e:
        flash(str(e), 'erro')
        return redirect(url_for('.apuracao', ano=ano, periodo=periodo))
    esc = glpi.escopos(servicos.equipes())[(tipo, id_)]
    meses = [(m, glpi.apurar(chave, dados, ano, m, esc)) for m in calculo.meses_do_periodo(periodo)]
    return render_template('glpi_chamados.html', ano=ano, periodo=periodo, metrica=METRICAS[chave],
                           chave=chave, dono=dono, tipo=tipo, meses=meses, nomes=_nomes_glpi(fonte),
                           link=fonte.link_chamado,
                           consolidado=glpi.consolidar(chave, [a for _, a in meses]))


@bp.cli.command('testar')
def testar():
    """Testa a conexão com o banco do GLPI e resume o último mês fechado."""
    ano, mes = calculo.ultimo_mes_fechado()
    fonte = glpi.fonte()
    try:
        dados = fonte.carregar(ano, [mes])
        grupos = fonte.grupos()
    except glpi.GLPIIndisponivel as e:
        raise SystemExit(f'ERRO: {e}') from None
    sol = dados.solucionados
    print(f'Conectado. {calculo.MESES_EXTENSO[mes - 1]}/{ano}:')
    print(f'  solucionados: {len(sol)} (indevidos: {sum(c.indevido for c in sol)}, '
          f'sem autor de solução: {sum(c.autor_solucao is None for c in sol)}, '
          f'com prazo: {sum(c.prazo is not None for c in sol)})')
    print(f'  em aberto no fim de algum mês: {len(dados.em_aberto)}')
    print(f'  grupos no GLPI: {len(grupos)}')
    for p in Pessoa.query.filter_by(ativo=True).order_by(Pessoa.nome):
        n = sum(1 for c in sol if p.glpi_usuario_id and c.autor_solucao == p.glpi_usuario_id and not c.indevido)
        print(f'  {p.nome:40} glpi_id={p.glpi_usuario_id or "-":>6}  solucionou {n}')


@bp.route('/vinculos', methods=['GET', 'POST'])
def vinculos():
    fonte = glpi.fonte()
    if request.method == 'POST':
        if not g.usuario.pode_editar:
            abort(403)
        for p in Pessoa.query.all():
            if f'usuario-{p.id}' in request.form:
                p.glpi_usuario_id = request.form.get(f'usuario-{p.id}', type=int) or None
        for e in Equipe.query.all():
            if f'grupos-presentes-{e.id}' in request.form:
                valores = ','.join(request.form.getlist(f'grupos-{e.id}')).split(',')
                ids = sorted({int(x) for x in (v.strip() for v in valores) if x.isdigit()})
                e.glpi_grupos = ','.join(map(str, ids)) or None
        db.session.commit()
        fonte.limpar_cache()
        flash('Vínculos com o GLPI salvos.', 'ok')
        return redirect(url_for('.vinculos'))

    pessoas = Pessoa.query.join(Equipe).order_by(Pessoa.ativo.desc(), Equipe.ordem, Pessoa.nome).all()
    todos = bool(request.args.get('todos'))
    usuarios, grupos, erro = [], [], None
    try:
        usuarios, grupos = fonte.usuarios(), fonte.grupos()
        if not todos:
            # O GLPI tem milhares de usuários (inclusive solicitantes): lista só quem atuou como técnico
            # nos últimos 6 meses, mais quem já está vinculado.
            ids = fonte.tecnicos_recentes() | {p.glpi_usuario_id for p in pessoas if p.glpi_usuario_id}
            usuarios = [u for u in usuarios if u['id'] in ids]
    except glpi.GLPIIndisponivel as e:
        erro = str(e)
    sugestoes = {p.id: glpi.sugerir_usuario(p.nome, usuarios) for p in pessoas if not p.glpi_usuario_id}
    return render_template('glpi_vinculos.html', pessoas=pessoas, equipes=servicos.equipes(),
                           usuarios=usuarios, grupos=grupos, sugestoes=sugestoes, erro=erro,
                           configurada=fonte.configurada, todos=todos)
