"""Regras de cálculo — funções puras, sem banco de dados.

Como a nota funciona
--------------------
1. Nota do mês de uma meta = % de atingimento do alvo, de 0 a TETO.
   - "maior é melhor":  realizado / alvo × 100
   - "menor é melhor":  alvo / realizado × 100
2. Nota da meta no período = média das notas dos meses que têm resultado lançado.
3. Nota da pessoa = média das notas das suas metas, ponderada pelo peso de cada meta.
   Metas sem nenhum lançamento no período ficam de fora; a "cobertura" mostra
   quanto do peso total foi efetivamente apurado.
4. Ranking: todos na mesma escala (0–TETO), independentemente da equipe. Só entra
   quem tem cobertura >= COBERTURA_MINIMA, para que ninguém lidere com uma única
   meta lançada.
"""
from dataclasses import dataclass, field
from datetime import date

TETO = 110.0
COBERTURA_MINIMA = 0.5

MESES = ['Jan', 'Fev', 'Mar', 'Abr', 'Mai', 'Jun', 'Jul', 'Ago', 'Set', 'Out', 'Nov', 'Dez']
MESES_EXTENSO = ['Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho', 'Julho',
                 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro']

PERIODOS = {'ano': ('Ano inteiro', tuple(range(1, 13))),
            'S1': ('1º semestre', (1, 2, 3, 4, 5, 6)),
            'S2': ('2º semestre', (7, 8, 9, 10, 11, 12)),
            'T1': ('1º trimestre', (1, 2, 3)),
            'T2': ('2º trimestre', (4, 5, 6)),
            'T3': ('3º trimestre', (7, 8, 9)),
            'T4': ('4º trimestre', (10, 11, 12))}
PERIODOS.update({f'M{m}': (MESES_EXTENSO[m - 1], (m,)) for m in range(1, 13)})


def meses_do_periodo(periodo):
    return PERIODOS.get(periodo, PERIODOS['ano'])[1]


def nome_periodo(periodo):
    return PERIODOS.get(periodo, PERIODOS['ano'])[0]


def ultimo_mes_fechado(hoje=None):
    """(ano, mês) do último mês já encerrado — o mês que normalmente se lança."""
    hoje = hoje or date.today()
    if hoje.month == 1:
        return hoje.year - 1, 12
    return hoje.year, hoje.month - 1


def nota_mensal(sentido, alvo, realizado):
    if realizado is None or alvo is None:
        return None
    if sentido == 'menor':
        if realizado <= 0:
            return TETO if alvo > 0 else 100.0
        if alvo <= 0:
            return 0.0
        nota = alvo / realizado * 100
    else:
        if alvo <= 0:
            return 100.0 if realizado >= alvo else 0.0
        nota = realizado / alvo * 100
    return max(0.0, min(TETO, nota))


def status_da_nota(nota, tolerancia):
    if nota is None:
        return 'sem'
    if nota >= 100:
        return 'ok'
    if nota >= 100 - (tolerancia or 0):
        return 'atencao'
    return 'abaixo'


def media_ponderada(itens):
    """itens: [(peso, nota|None)] -> (nota|None, cobertura 0..1)."""
    peso_total = sum(p for p, _ in itens if p > 0)
    com_nota = [(p, n) for p, n in itens if n is not None and p > 0]
    peso_apurado = sum(p for p, _ in com_nota)
    if not peso_apurado:
        return None, 0.0
    nota = sum(p * n for p, n in com_nota) / peso_apurado
    return nota, (peso_apurado / peso_total if peso_total else 0.0)


@dataclass
class Mes:
    mes: int
    alvo: float
    realizado: float | None
    nota: float | None
    status: str


@dataclass
class AvaliacaoMeta:
    meta: object
    meses: list  # [Mes] de todos os meses do período
    nota: float | None
    status: str

    @property
    def meses_apurados(self):
        return sum(1 for m in self.meses if m.realizado is not None)


@dataclass
class Avaliacao:
    """Consolidado de uma pessoa (ou das metas coletivas de uma equipe)."""
    dono: object
    metas: list = field(default_factory=list)  # [AvaliacaoMeta]
    nota: float | None = None
    cobertura: float = 0.0
    posicao: int | None = None
    posicao_equipe: int | None = None

    @property
    def elegivel(self):
        return self.nota is not None and self.cobertura >= COBERTURA_MINIMA


def avaliar_meta(meta, meses, resultados):
    """resultados: {(meta_id, mes): obj com .realizado e .alvo_mes}."""
    ind = meta.indicador
    linhas = []
    for m in meses:
        r = resultados.get((meta.id, m))
        alvo = r.alvo_mes if r is not None and r.alvo_mes is not None else meta.alvo
        realizado = r.realizado if r is not None else None
        nota = nota_mensal(ind.sentido, alvo, realizado)
        linhas.append(Mes(m, alvo, realizado, nota, status_da_nota(nota, ind.tolerancia)))
    notas = [x.nota for x in linhas if x.nota is not None]
    nota = sum(notas) / len(notas) if notas else None
    return AvaliacaoMeta(meta, linhas, nota, status_da_nota(nota, ind.tolerancia))


def avaliar(dono, metas, meses, resultados):
    av = Avaliacao(dono, [avaliar_meta(mt, meses, resultados) for mt in metas])
    av.nota, av.cobertura = media_ponderada([(a.meta.peso, a.nota) for a in av.metas])
    return av


def classificar(avaliacoes):
    """Define posicao (geral) e posicao_equipe; devolve a lista ordenada."""
    def chave(a):
        return (not a.elegivel, -(a.nota or 0), a.dono.nome)

    ordenadas = sorted(avaliacoes, key=chave)
    pos_por_equipe = {}
    for i, a in enumerate(x for x in ordenadas if x.elegivel):
        a.posicao = i + 1
        eq = a.dono.equipe_id
        pos_por_equipe[eq] = pos_por_equipe.get(eq, 0) + 1
        a.posicao_equipe = pos_por_equipe[eq]
    return ordenadas
