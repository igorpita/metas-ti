"""Migra o banco da versão 1 (data/metas.db) para o novo modelo (data/gestao_metas.db).

Uso:
    python -m scripts.migrar_v1 [--origem data/metas.db] [--destino data/gestao_metas.db]
                                [--mapa scripts/mapa_pessoas_v1.json] [--substituir]

- O banco v1 nunca é alterado; uma cópia dele é guardada em DATA_DIR/legado/.
- Pessoas duplicadas são unidas conforme o mapa (veja o JSON).
- Lançamentos de meses que ainda não terminaram são descartados (alvos mensais são mantidos).
- A matriz de competências é exportada para CSV em DATA_DIR/legado/ (o módulo saiu do sistema).
- Um relatório é impresso e salvo em DATA_DIR/legado/relatorio_migracao.txt.
"""
import argparse
import csv
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from gestao import create_app  # noqa: E402
from gestao.models import Equipe, Indicador, Meta, Pessoa, Resultado, Usuario, db  # noqa: E402


# Métricas GLPI da v1 -> v2. 'tma_minutos' não é convertida (v2 mede em horas: revise o alvo e escolha à mão).
METRICAS_V1 = {'chamados_resolvidos': 'chamados', 'sla_cumprido': 'sla', 'incidentes': 'incidentes',
               'taxa_n1': 'resolucao_equipe'}


class Relatorio:
    def __init__(self):
        self.linhas = []

    def __call__(self, texto=''):
        print(texto)
        self.linhas.append(texto)


def ler_v1(caminho):
    con = sqlite3.connect(f'file:{caminho}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row

    def q(sql):
        return [dict(r) for r in con.execute(sql)]

    dados = {
        'pessoas': {r['id']: r for r in q('select * from people')},
        'indicadores': q('select * from indicators'),
        'valores': q('select * from "values"'),
        'usuarios': q('select * from users'),
        'competencias': q('select * from competencies'),
        'avaliacoes': q('select * from member_competencies'),
    }
    con.close()
    return dados


def guardar_legado(origem, pasta, dados):
    pasta.mkdir(parents=True, exist_ok=True)
    copia = pasta / f'metas_v1_{datetime.now():%Y%m%d_%H%M%S}.db'
    src, dst = sqlite3.connect(f'file:{origem}?mode=ro', uri=True), sqlite3.connect(copia)
    src.backup(dst)
    src.close()
    dst.close()
    for nome, linhas in (('competencias.csv', dados['competencias']),
                         ('avaliacoes_competencias.csv', dados['avaliacoes'])):
        if linhas:
            with open(pasta / nome, 'w', newline='', encoding='utf-8-sig') as f:
                w = csv.DictWriter(f, fieldnames=list(linhas[0]), delimiter=';')
                w.writeheader()
                w.writerows(linhas)
    return copia


def moda(valores):
    valores = [v for v in valores if v is not None]
    return Counter(valores).most_common(1)[0][0] if valores else None


def migrar(dados, mapa, ano_hoje, mes_hoje, rel):
    """Grava no banco de destino (contexto de app já ativo)."""
    # Equipes
    equipes = {}
    for cod, e in mapa['equipes'].items():
        equipes[cod] = Equipe(nome=e['nome'], ordem=e['ordem'])
        db.session.add(equipes[cod])

    # Pessoas (com junção)
    pessoas = []  # (Pessoa nova, cod equipe, id origem, [ids cópias])
    usados = set()
    for p in mapa['pessoas']:
        # Cadastros v1 com id numérico vieram da importação do GLPI: o id é o users_id do GLPI.
        glpi_id = next((int(x) for x in [p['origem'], *p['copias']] if x.isdigit()), None)
        nova = Pessoa(nome=p['nome'], cargo=p['cargo'], equipe=equipes[p['equipe']], ativo=True,
                      glpi_usuario_id=glpi_id)
        db.session.add(nova)
        pessoas.append((nova, p['equipe'], p['origem'], p['copias']))
        usados.update([p['origem'], *p['copias']])
    descartadas = [d for pid, d in dados['pessoas'].items() if pid not in usados]

    # Indicadores
    indicadores = {}
    for i in dados['indicadores']:
        indicadores[i['id']] = Indicador(
            nome=i['nome'], unidade=i['unidade'] or 'un',
            sentido='menor' if i['sentido'] == 'menor' else 'maior',
            tolerancia=i['tolerancia'] or 0.0, ativo=bool(i['ativo']),
            equipe=equipes.get(i['team']),
            metrica_glpi=METRICAS_V1.get(i.get('glpi_metric')) if i.get('fonte_dados') == 'glpi' else None)
        db.session.add(indicadores[i['id']])
    db.session.flush()

    # Índice de valores v1: (scope, indicador, mês 1..12) -> {meta, realizado}
    valores = defaultdict(dict)
    anos = set()
    cont = Counter()
    # 'team' (o que a tela v1 exibia) tem prioridade sobre 'team_n1' (gravado só pelo sync do GLPI).
    for v in sorted(dados['valores'], key=lambda v: v['scope'] != 'team'):
        anos.add(v['year'])
        escopo = 'team' if v['scope'].startswith('team') else v['scope']  # 'team_n1' -> 'team'
        chave = (v['year'], v['indicator_id'], v['month'] + 1)
        atual = valores[escopo].get(chave)
        if atual is not None and atual['realizado'] is not None and v['realizado'] is not None:
            cont['repetidos_iguais' if atual['realizado'] == v['realizado'] else 'conflitos_copia_ignorada'] += 1
        if atual is None or (atual['realizado'] is None and v['realizado'] is not None):
            valores[escopo][chave] = v

    def mes_futuro(ano, mes):
        return (ano, mes) >= (ano_hoje, mes_hoje)  # mês corrente ainda não terminou

    alvo_padrao = []  # metas individuais cujo alvo veio do padrão do indicador

    def criar_meta(ano, ind_v1, escopos, **dono):
        """escopos: [principal, *cópias] (chaves de `valores`)."""
        principal = valores.get(escopos[0], {})
        metas_mes = [principal.get((ano, ind_v1['id'], m), {}).get('meta') for m in range(1, 13)]
        alvo = moda(metas_mes)
        if alvo is None:
            alvo = ind_v1['metaPadrao'] or 0.0
            if 'pessoa' in dono:
                alvo_padrao.append(f"{dono['pessoa'].nome} — {ind_v1['nome']} (alvo {alvo:g})")
        meta = Meta(ano=ano, indicador=indicadores[ind_v1['id']], alvo=alvo, peso=1.0, **dono)
        db.session.add(meta)
        cont['metas'] += 1
        for mes in range(1, 13):
            k = (ano, ind_v1['id'], mes)
            alvo_mes = metas_mes[mes - 1]
            alvo_mes = alvo_mes if alvo_mes is not None and alvo_mes != alvo else None
            realizado = None
            for i, esc in enumerate(escopos):
                r = valores.get(esc, {}).get(k, {}).get('realizado')
                if r is None:
                    continue
                if realizado is None:
                    realizado = r
                    if i > 0:
                        cont['lanc_vindos_de_copias'] += 1
                elif r != realizado:
                    cont['conflitos_copia_ignorada'] += 1
                else:
                    cont['repetidos_iguais'] += 1
            if realizado is not None and mes_futuro(ano, mes):
                cont['lanc_futuros_descartados'] += 1
                realizado = None
            if realizado is not None or alvo_mes is not None:
                db.session.add(Resultado(meta=meta, mes=mes, realizado=realizado, alvo_mes=alvo_mes))
                cont['resultados'] += 1 if realizado is not None else 0

    for ano in sorted(anos):
        for ind in dados['indicadores']:
            escopo = ind['escopo'] or 'equipe'
            if escopo in ('equipe', 'ambos') and ind['team'] in equipes:
                criar_meta(ano, ind, ['team'], equipe=equipes[ind['team']])
            if escopo in ('membro', 'ambos'):
                for nova, cod, origem, copias in pessoas:
                    if cod == ind['team']:
                        criar_meta(ano, ind, [f'p_{origem}'] + [f'p_{c}' for c in copias], pessoa=nova)

    # Lançamentos que não couberam em nenhuma meta (indicador de outra equipe, pessoa descartada…)
    escopos_migrados = {'team'}
    for nova, cod, origem, copias in pessoas:
        ids_ind = {i['id'] for i in dados['indicadores']
                   if i['team'] == cod and (i['escopo'] or 'equipe') in ('membro', 'ambos')}
        for esc in [f'p_{origem}'] + [f'p_{c}' for c in copias]:
            escopos_migrados.add(esc)
            for (ano, ind_id, mes), v in valores.get(esc, {}).items():
                if v['realizado'] is not None and ind_id not in ids_ind:
                    cont['lanc_descartados_outra_equipe'] += 1
    for esc, vals in valores.items():
        if esc not in escopos_migrados:
            cont['lanc_descartados_pessoa_fora'] += sum(1 for v in vals.values() if v['realizado'] is not None)

    # Usuários (mesmas senhas)
    for u in dados['usuarios']:
        db.session.add(Usuario(username=u['username'], nome=u['nome'], password_hash=u['password_hash'],
                               papel=mapa['papeis_usuarios'].get(u['role'], 'leitor'), ativo=bool(u['ativo'])))

    db.session.commit()

    rel(f'Equipes: {len(equipes)} | Pessoas: {len(pessoas)} (de {len(dados["pessoas"])} cadastros v1) | '
        f'Indicadores: {len(indicadores)} | Usuários: {len(dados["usuarios"])}')
    rel(f'Metas criadas: {cont["metas"]} | Resultados com realizado: {cont["resultados"]}')
    rel(f'Lançamentos aproveitados de cadastros duplicados: {cont["lanc_vindos_de_copias"]}')
    rel(f'Valores repetidos e idênticos entre cópias (unificados): {cont["repetidos_iguais"]}')
    rel(f'Divergências entre cópias (mantido o valor do cadastro principal / da tela v1): '
        f'{cont["conflitos_copia_ignorada"]}')
    rel(f'Total de realizados no v1: {sum(1 for v in dados["valores"] if v["realizado"] is not None)}')
    rel(f'Descartados — meses que ainda não terminaram: {cont["lanc_futuros_descartados"]}')
    rel(f'Descartados — indicador de outra equipe (ex.: sync GLPI na N1): {cont["lanc_descartados_outra_equipe"]}')
    rel(f'Descartados — cadastros fora do mapa: {cont["lanc_descartados_pessoa_fora"]}')
    rel('')
    rel('Cadastros v1 descartados: ' + (', '.join(f"{d['nome']} ({d['id']})" for d in descartadas) or 'nenhum'))
    rel('')
    rel('REVISAR — metas individuais sem alvo próprio no v1 (usam o alvo padrão do indicador, '
        'que às vezes era o alvo da equipe inteira):')
    for linha in alvo_padrao:
        rel(f'  - {linha}')
    rel('')
    rel('Todas as metas foram criadas com peso 1. Ajuste os pesos em "Metas do ano".')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--origem', default=str(RAIZ / 'data' / 'metas.db'))
    ap.add_argument('--destino', default=str(RAIZ / 'data' / 'gestao_metas.db'))
    ap.add_argument('--mapa', default=str(Path(__file__).with_name('mapa_pessoas_v1.json')))
    ap.add_argument('--substituir', action='store_true', help='apaga o destino se já existir')
    args = ap.parse_args()

    origem, destino = Path(args.origem).resolve(), Path(args.destino).resolve()
    if not origem.exists():
        sys.exit(f'Banco v1 não encontrado: {origem}')
    if destino.exists():
        if not args.substituir:
            sys.exit(f'O destino já existe: {destino}\nUse --substituir para recriá-lo a partir do v1.')
        destino.unlink()

    mapa = json.loads(Path(args.mapa).read_text(encoding='utf-8'))
    dados = ler_v1(origem)
    rel = Relatorio()
    pasta_legado = destino.parent / 'legado'
    copia = guardar_legado(origem, pasta_legado, dados)
    rel(f'Migração v1 -> v2 em {datetime.now():%d/%m/%Y %H:%M}')
    rel(f'Origem: {origem}\nCópia de segurança do v1: {copia}\nDestino: {destino}')
    rel(f'Competências exportadas para: {pasta_legado}')
    rel('')

    app = create_app({'SQLALCHEMY_DATABASE_URI': f'sqlite:///{destino}', 'CRIAR_ADMIN_INICIAL': False})
    hoje = date.today()
    with app.app_context():
        migrar(dados, mapa, hoje.year, hoje.month, rel)

    (pasta_legado / 'relatorio_migracao.txt').write_text('\n'.join(rel.linhas), encoding='utf-8')


if __name__ == '__main__':
    main()
