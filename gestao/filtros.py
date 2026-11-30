"""Filtros e helpers de apresentação usados nos templates."""
from markupsafe import Markup

from . import calculo

STATUS = {
    'ok': ('Atingida', 'ok'),
    'atencao': ('Atenção', 'atencao'),
    'abaixo': ('Abaixo', 'abaixo'),
    'sem': ('Sem dados', 'sem'),
}


def num(valor, casas=None):
    """Número no formato brasileiro, sem casas decimais desnecessárias."""
    if valor is None:
        return '—'
    if casas is None:
        casas = 0 if float(valor).is_integer() else (1 if abs(valor) >= 10 else 2)
    texto = f'{valor:,.{casas}f}'
    return texto.replace(',', '§').replace('.', ',').replace('§', '.')


def nota(valor):
    return '—' if valor is None else num(valor, 1)


def pct(valor):
    return '—' if valor is None else f'{round(valor * 100)}%'


def valor_input(valor):
    """Valor para <input>: vazio se None; vírgula decimal."""
    if valor is None:
        return ''
    return num(valor).replace('.', '') if float(valor).is_integer() else str(valor).replace('.', ',')


def classe_nota(valor, tolerancia=5):
    return calculo.status_da_nota(valor, tolerancia)


def selo(status):
    rotulo, cls = STATUS.get(status, STATUS['sem'])
    return Markup(f'<span class="selo selo-{cls}">{rotulo}</span>')


def grafico_meses(av_meta, largura=260, altura=64):
    """Mini gráfico SVG: barras = realizado, traço = alvo do mês. Funciona na impressão."""
    meses = av_meta.meses
    maximo = max([m.alvo or 0 for m in meses] + [m.realizado or 0 for m in meses] + [1])
    n = len(meses)
    passo = largura / n
    barra = passo * 0.62
    base = altura - 12
    escala = (base - 4) / maximo
    partes = [f'<svg class="mini-grafico" viewBox="0 0 {largura} {altura}" '
              f'width="{largura}" height="{altura}" role="img" aria-label="Realizado x alvo por mês">']
    for i, m in enumerate(meses):
        x = i * passo + (passo - barra) / 2
        if m.realizado is not None:
            h = max(1.5, m.realizado * escala)
            partes.append(f'<rect class="b-{m.status}" x="{x:.1f}" y="{base - h:.1f}" '
                          f'width="{barra:.1f}" height="{h:.1f}" rx="1.5"><title>'
                          f'{calculo.MESES[m.mes - 1]}: {num(m.realizado)} (alvo {num(m.alvo)})</title></rect>')
        if m.alvo is not None:
            y = base - m.alvo * escala
            partes.append(f'<line class="alvo" x1="{x - 1:.1f}" x2="{x + barra + 1:.1f}" y1="{y:.1f}" y2="{y:.1f}"/>')
        partes.append(f'<text x="{x + barra / 2:.1f}" y="{altura - 2}">{calculo.MESES[m.mes - 1][0]}</text>')
    partes.append('</svg>')
    return Markup(''.join(partes))


def registrar(app):
    app.jinja_env.filters.update(num=num, nota=nota, pct=pct, valor_input=valor_input,
                                 classe_nota=classe_nota, selo=selo)
    app.jinja_env.globals.update(
        MESES=calculo.MESES, MESES_EXTENSO=calculo.MESES_EXTENSO, PERIODOS=calculo.PERIODOS,
        TETO=calculo.TETO, COBERTURA_MINIMA=calculo.COBERTURA_MINIMA, grafico_meses=grafico_meses)
