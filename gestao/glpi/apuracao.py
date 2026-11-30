"""Cálculo das métricas do GLPI a partir de uma lista de chamados (funções puras).

Regras (iguais às exibidas na tela de apuração):
- Chamado "solucionado no mês" = data de solução dentro do mês.
- Crédito individual = quem registrou a solução (última solução não recusada). Se o chamado foi encerrado
  sem solução registrada e tem um único técnico atribuído, o crédito vai para esse técnico.
  Equipe = soma dos chamados solucionados pelos membros vinculados da equipe.
- Chamados em categoria "indevida" (ex.: "0 - Chamado Indevido > …") ficam fora das métricas.
- SLA: só entram chamados com prazo de solução definido; cumprido = solução <= prazo.
- Tempo médio de solução: média do tempo de solução calculado pelo GLPI (considera o calendário), em horas.
- Backlog vencido: chamados em aberto no último instante do mês; % dos que já tinham passado do prazo.
  Usa a atribuição ATUAL do chamado (técnico/grupo), pois o GLPI não guarda quem estava atribuído no passado.
- Chamados indevidos: dos chamados solucionados no mês (incluindo os indevidos), % em categoria indevida.
  Crédito igual ao dos chamados (quem registrou a solução / membros da equipe).
- Resolvidos pela equipe (só equipe): de TODOS os chamados solucionados no mês (sem indevidos), % cuja
  solução foi registrada por um membro da equipe. Para o Service Desk = taxa de resolução no 1º nível.
"""
from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class Chamado:
    id: int
    titulo: str
    tipo: int                      # 1 = incidente, 2 = requisição
    abertura: datetime
    solucao: datetime | None       # data de solução (ou fechamento, se não houver)
    prazo: datetime | None         # prazo de solução (SLA)
    duracao_seg: int | None        # tempo de solução calculado pelo GLPI
    categoria: str
    indevido: bool
    autor_solucao: int | None      # users_id de quem registrou a solução
    tecnicos: frozenset = frozenset()          # técnicos atribuídos (atual)
    grupos: frozenset = frozenset()            # grupos atribuídos (atual)
    autor_por_atribuicao: bool = False         # sem solução registrada: crédito ao único técnico atribuído

    @property
    def no_prazo(self):
        if self.prazo is None or self.solucao is None:
            return None
        return self.solucao <= self.prazo

    @property
    def incidente(self):
        return self.tipo == 1


@dataclass
class DadosGLPI:
    """Chamados carregados para um conjunto de meses."""
    solucionados: list            # solucionados no período (inclui indevidos, filtrados depois)
    em_aberto: list               # candidatos a backlog em algum fim de mês do período
    carregado_em: datetime = field(default_factory=datetime.now)


@dataclass(frozen=True)
class Escopo:
    """Para quem a métrica é calculada."""
    tipo: str                          # 'pessoa' | 'equipe'
    usuario: int | None = None         # pessoa: users_id do GLPI
    membros: frozenset = frozenset()   # equipe: users_id dos membros vinculados
    grupos: frozenset = frozenset()    # equipe: groups_id da equipe


@dataclass(frozen=True)
class Metrica:
    nome: str
    unidade: str
    sentido: str
    explicacao: str
    so_equipe: bool = False


METRICAS = {
    'chamados': Metrica('Chamados solucionados', 'un', 'maior',
                        'Chamados com solução no mês registrada pela pessoa (ou por membros da equipe).'),
    'incidentes': Metrica('Incidentes solucionados', 'un', 'maior',
                          'Chamados do tipo Incidente com solução no mês.'),
    'sla': Metrica('SLA de solução cumprido', '%', 'maior',
                   '% dos chamados solucionados no mês, com prazo definido, resolvidos dentro do prazo.'),
    'tempo_medio': Metrica('Tempo médio de solução', 'h', 'menor',
                           'Média do tempo de solução (calculado pelo GLPI) dos chamados solucionados no mês.'),
    'backlog_vencido': Metrica('Backlog vencido no fim do mês', '%', 'menor',
                               '% dos chamados em aberto no fim do mês que já estavam fora do prazo '
                               '(pela atribuição atual do chamado).'),
    'indevidos': Metrica('Chamados indevidos', '%', 'menor',
                         '% dos chamados solucionados no mês (pela pessoa ou pelos membros da equipe) que estão '
                         'em categoria de chamado indevido.'),
    'resolucao_equipe': Metrica('Resolvidos pela equipe (% do total)', '%', 'maior',
                                'Dos chamados solucionados no mês (todos, de qualquer técnico), % cuja solução foi '
                                'registrada por um membro da equipe. Para o N1 = taxa de resolução no 1º nível.',
                                so_equipe=True),
}


@dataclass
class Apurado:
    valor: float | None
    base: list            # chamados que compõem o cálculo (para conferência)
    destaque: set = field(default_factory=set)  # ids "contados" no numerador (ex.: no prazo, vencidos)
    observacao: str = ''


def limites_do_mes(ano, mes):
    inicio = datetime(ano, mes, 1)
    fim = datetime(ano + (mes == 12), mes % 12 + 1, 1)
    return inicio, fim


def _do_escopo_por_autor(chamados, escopo):
    if escopo.tipo == 'pessoa':
        return [c for c in chamados if escopo.usuario is not None and c.autor_solucao == escopo.usuario]
    return [c for c in chamados if c.autor_solucao in escopo.membros]


def solucionados(dados, ano, mes, escopo, com_indevidos=False):
    inicio, fim = limites_do_mes(ano, mes)
    do_mes = [c for c in dados.solucionados
              if c.solucao and inicio <= c.solucao < fim and (com_indevidos or not c.indevido)]
    return _do_escopo_por_autor(do_mes, escopo)


def _pct(parte, total):
    return round(parte / total * 100, 1) if total else None


def apurar(chave, dados, ano, mes, escopo):
    metrica = METRICAS[chave]
    if metrica.so_equipe and escopo.tipo != 'equipe':
        return Apurado(None, [], observacao='métrica apurada só para a equipe')
    if escopo.tipo == 'pessoa' and escopo.usuario is None:
        return Apurado(None, [], observacao='pessoa sem vínculo com o GLPI')
    if escopo.tipo == 'equipe' and not (escopo.membros or escopo.grupos):
        return Apurado(None, [], observacao='equipe sem vínculo com o GLPI')

    if chave == 'chamados':
        base = solucionados(dados, ano, mes, escopo)
        return Apurado(float(len(base)), base, {c.id for c in base})

    if chave == 'incidentes':
        base = [c for c in solucionados(dados, ano, mes, escopo) if c.incidente]
        return Apurado(float(len(base)), base, {c.id for c in base})

    if chave == 'sla':
        todos = solucionados(dados, ano, mes, escopo)
        base = [c for c in todos if c.prazo is not None]
        ok = {c.id for c in base if c.no_prazo}
        sem = len(todos) - len(base)
        return Apurado(_pct(len(ok), len(base)), base, ok,
                       f'{sem} chamado(s) sem prazo definido ficaram fora' if sem else '')

    if chave == 'indevidos':
        base = solucionados(dados, ano, mes, escopo, com_indevidos=True)
        indevidos = {c.id for c in base if c.indevido}
        return Apurado(_pct(len(indevidos), len(base)), base, indevidos)

    if chave == 'tempo_medio':
        todos = solucionados(dados, ano, mes, escopo)
        base = [c for c in todos if c.duracao_seg and c.duracao_seg > 0]
        valor = round(sum(c.duracao_seg for c in base) / len(base) / 3600, 1) if base else None
        return Apurado(valor, base, {c.id for c in base})

    if chave == 'backlog_vencido':
        _, fim = limites_do_mes(ano, mes)
        abertos = [c for c in dados.em_aberto
                   if c.abertura and c.abertura < fim and (c.solucao is None or c.solucao >= fim) and not c.indevido]
        if escopo.tipo == 'pessoa':
            base = [c for c in abertos if escopo.usuario in c.tecnicos]
        else:
            base = [c for c in abertos if (c.grupos & escopo.grupos) or (c.tecnicos & escopo.membros)]
        vencidos = {c.id for c in base if c.prazo is not None and c.prazo < fim}
        return Apurado(_pct(len(vencidos), len(base)), base, vencidos)

    if chave == 'resolucao_equipe':
        if not escopo.membros:
            return Apurado(None, [], observacao='equipe sem membros vinculados ao GLPI')
        inicio, fim = limites_do_mes(ano, mes)
        base = [c for c in dados.solucionados if c.solucao and inicio <= c.solucao < fim and not c.indevido]
        da_equipe = {c.id for c in base if c.autor_solucao in escopo.membros}
        return Apurado(_pct(len(da_equipe), len(base)), base, da_equipe)

    raise KeyError(chave)


def consolidar(chave, apurados):
    """Junta os meses de um período num valor só (somas e % recalculados sobre o total)."""
    apurados = [a for a in apurados if a.valor is not None or a.base]
    if not apurados:
        return None
    if chave in ('chamados', 'incidentes'):
        return float(sum(len(a.base) for a in apurados))
    if chave == 'backlog_vencido':  # foto do último mês do período
        return apurados[-1].valor
    if chave == 'tempo_medio':
        base = [c for a in apurados for c in a.base]
        return round(sum(c.duracao_seg for c in base) / len(base) / 3600, 1) if base else None
    total = sum(len(a.base) for a in apurados)
    return _pct(sum(len(a.destaque) for a in apurados), total)
