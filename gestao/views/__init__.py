from datetime import date

from flask import request

from .. import calculo


class EntradaInvalida(ValueError):
    pass


def ler_numero(texto, obrigatorio=False):
    """Aceita '1.234,5', '1234.5', '95%', ''. Devolve float ou None."""
    texto = (texto or '').strip().replace('%', '').replace(' ', '')
    if not texto:
        if obrigatorio:
            raise EntradaInvalida('valor obrigatório')
        return None
    if ',' in texto:
        texto = texto.replace('.', '').replace(',', '.')
    try:
        return float(texto)
    except ValueError:
        raise EntradaInvalida(f'"{texto}" não é um número') from None


def filtros_da_tela(periodo_padrao='ano'):
    """ano, periodo, equipe_id vindos da query string, com padrões sensatos."""
    ano_fechado, _ = calculo.ultimo_mes_fechado()
    ano = request.args.get('ano', type=int) or ano_fechado
    periodo = request.args.get('periodo') or periodo_padrao
    if periodo not in calculo.PERIODOS:
        periodo = periodo_padrao
    equipe_id = request.args.get('equipe', type=int)
    return ano, periodo, equipe_id


def ano_atual():
    return date.today().year
