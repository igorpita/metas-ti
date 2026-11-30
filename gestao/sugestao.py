"""Sugestão de alvos: média dos últimos meses fechados + uma taxa de desafio.

Regras do desafio (alvo mensal):
- Quantidades ("maior é melhor"): média × (1 + desafio). Ex.: 100 chamados/mês, 20% → 120.
- Quantidades ("menor é melhor"): média × (1 − desafio).
- Percentuais: fecha uma fração da distância até o ideal (100% ou 0%). Ex.: SLA 90%, metade → 95%;
  backlog vencido 20%, metade → 10%. Assim o desafio nunca passa de 100% nem fica impossível.
"""
import math
from collections import defaultdict

from . import calculo, glpi
from .models import Meta, Resultado

DESAFIO_PADRAO = 20      # % a mais (ou a menos) sobre a média, para quantidades
FECHA_PADRAO = 50        # % da distância até 100% (ou 0%) que o alvo avança, para percentuais
MESES_PADRAO = 3


def meses_base(n, hoje=None):
    """Os n últimos meses fechados, do mais antigo ao mais recente: [(ano, mes), ...]."""
    ano, mes = calculo.ultimo_mes_fechado(hoje)
    res = []
    for _ in range(n):
        res.append((ano, mes))
        ano, mes = (ano - 1, 12) if mes == 1 else (ano, mes - 1)
    return res[::-1]


def alvo_desafiador(media, unidade, sentido, desafio=DESAFIO_PADRAO, fecha=FECHA_PADRAO):
    """Alvo sugerido a partir da média histórica. desafio e fecha em % (20 = 20%)."""
    if media is None:
        return None
    if unidade == '%':
        alvo = media + (100 - media) * fecha / 100 if sentido == 'maior' else media * (1 - fecha / 100)
        if sentido == 'maior' and media >= 100:
            alvo = media
        return round(min(max(alvo, 0.0), 100.0), 1)
    alvo = media * (1 + desafio / 100) if sentido == 'maior' else media * (1 - desafio / 100)
    alvo = max(alvo, 0.0)
    if unidade == 'un' and sentido == 'maior':
        return float(math.ceil(round(alvo, 6)))      # 100 × 1,2 = 120 (e não 121 por arredondamento)
    return round(alvo, 1)


def historico(chaves, meses):
    """Valores mês a mês de cada (indicador, tipo, dono_id) nos meses de base.

    Para indicadores com métrica GLPI usa o valor apurado no GLPI (a mesma regra que vai medir a meta);
    nos demais, ou se o GLPI não tiver o número, usa o resultado lançado.
    Retorna ({(indicador_id, tipo, dono_id): {(ano, mes): (valor, 'GLPI'|'lançado')}}, aviso|None).
    """
    anos = sorted({a for a, _ in meses})
    lancados = {}
    q = Resultado.query.join(Meta).filter(Meta.ano.in_(anos), Resultado.realizado.isnot(None))
    for r in q:
        m = r.meta
        tipo, dono = ('equipe', m.equipe_id) if m.coletiva else ('pessoa', m.pessoa_id)
        lancados[(m.indicador_id, tipo, dono, m.ano, r.mes)] = r.realizado

    glpi_vals, aviso = {}, None
    com_glpi = [c for c in chaves if c[0].metrica_glpi in glpi.METRICAS]
    fonte = glpi.fonte()
    if com_glpi and fonte.configurada:
        from . import servicos
        escopos = glpi.escopos(servicos.equipes())
        try:
            for ano in anos:
                ms = [m for a, m in meses if a == ano]
                dados = fonte.carregar(ano, ms)
                for ind, tipo, dono in com_glpi:
                    esc = escopos.get((tipo, dono))
                    if esc is None:
                        continue
                    for mes in ms:
                        v = glpi.apurar(ind.metrica_glpi, dados, ano, mes, esc).valor
                        if v is not None:
                            glpi_vals[(ind.id, tipo, dono, ano, mes)] = v
        except glpi.GLPIIndisponivel as e:
            aviso = f'GLPI indisponível, usando só os resultados lançados: {e}'

    res = defaultdict(dict)
    for ind, tipo, dono in chaves:
        for ano, mes in meses:
            k = (ind.id, tipo, dono, ano, mes)
            if k in glpi_vals:
                res[(ind.id, tipo, dono)][(ano, mes)] = (glpi_vals[k], 'GLPI')
            elif k in lancados:
                res[(ind.id, tipo, dono)][(ano, mes)] = (lancados[k], 'lançado')
    return res, aviso


def media(valores):
    vs = [v for v, _ in valores.values()]
    return sum(vs) / len(vs) if vs else None


def sugerir(chaves, meses, desafio=DESAFIO_PADRAO, fecha=FECHA_PADRAO):
    """{(indicador_id, tipo, dono_id): (alvo_sugerido|None, media|None, valores)} + aviso."""
    hist, aviso = historico(chaves, meses)
    res = {}
    for ind, tipo, dono in chaves:
        vals = hist.get((ind.id, tipo, dono), {})
        med = media(vals)
        res[(ind.id, tipo, dono)] = (alvo_desafiador(med, ind.unidade, ind.sentido, desafio, fecha), med, vals)
    return res, aviso
