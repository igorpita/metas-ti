from types import SimpleNamespace as NS

import pytest

from gestao import calculo
from gestao.calculo import TETO, nota_mensal, status_da_nota


@pytest.mark.parametrize('sentido,alvo,real,esperado', [
    ('maior', 200, 180, 90.0),
    ('maior', 90, 95, 105.56),
    ('maior', 100, 500, TETO),          # teto
    ('maior', 100, -5, 0.0),             # piso
    ('maior', 0, 3, 100.0),              # alvo zero: qualquer coisa >= 0 atinge
    ('menor', 5, 4, 110.0),              # 125% vira teto
    ('menor', 5, 10, 50.0),
    ('menor', 5, 0, TETO),               # zero ocorrências com alvo > 0
    ('menor', 0, 0, 100.0),              # alvo zero e realizado zero
    ('menor', 0, 2, 0.0),                # alvo zero e houve ocorrência
    ('maior', 100, None, None),
])
def test_nota_mensal(sentido, alvo, real, esperado):
    n = nota_mensal(sentido, alvo, real)
    assert (n is None and esperado is None) or n == pytest.approx(esperado, abs=0.01)


def test_status_usa_tolerancia():
    assert status_da_nota(100, 5) == 'ok'
    assert status_da_nota(96, 5) == 'atencao'
    assert status_da_nota(94.9, 5) == 'abaixo'
    assert status_da_nota(None, 5) == 'sem'


def test_media_ponderada_ignora_metas_sem_dado_e_informa_cobertura():
    nota, cob = calculo.media_ponderada([(3, 100.0), (1, 60.0), (1, None)])
    assert nota == pytest.approx(90.0)
    assert cob == pytest.approx(0.8)
    assert calculo.media_ponderada([(1, None)]) == (None, 0.0)


def _meta(id_, alvo, peso=1, sentido='maior'):
    return NS(id=id_, alvo=alvo, peso=peso, indicador=NS(sentido=sentido, tolerancia=5))


def test_avaliar_usa_alvo_do_mes_e_media_dos_meses():
    m = _meta(1, 100)
    res = {(1, 1): NS(realizado=80, alvo_mes=None),
           (1, 2): NS(realizado=50, alvo_mes=50)}     # alvo excepcional em fevereiro
    av = calculo.avaliar_meta(m, (1, 2, 3), res)
    assert [x.nota for x in av.meses] == [80.0, 100.0, None]
    assert av.nota == pytest.approx(90.0)
    assert av.meses_apurados == 2


def test_ranking_entre_equipes_e_cobertura_minima():
    res = {(1, 1): NS(realizado=100, alvo_mes=None),   # A: 100
           (2, 1): NS(realizado=3, alvo_mes=None),     # B (menor é melhor, alvo 4): 110 (teto)
           (3, 1): NS(realizado=50, alvo_mes=None)}    # C: só 1 de 3 metas apurada
    a = NS(id=1, nome='Ana', equipe_id=10)
    b = NS(id=2, nome='Bruno', equipe_id=20)
    c = NS(id=3, nome='Caio', equipe_id=10)
    avs = calculo.classificar([
        calculo.avaliar(a, [_meta(1, 100)], (1,), res),
        calculo.avaliar(b, [_meta(2, 4, sentido='menor')], (1,), res),
        calculo.avaliar(c, [_meta(3, 100), _meta(4, 10), _meta(5, 10)], (1,), res),
    ])
    assert [x.dono.nome for x in avs] == ['Bruno', 'Ana', 'Caio']
    assert (avs[0].posicao, avs[1].posicao, avs[2].posicao) == (1, 2, None)
    assert avs[1].posicao_equipe == 1      # Ana é a 1ª da equipe 10
    assert not avs[2].elegivel             # cobertura 1/3 < 50%


def test_periodos():
    assert calculo.meses_do_periodo('T2') == (4, 5, 6)
    assert calculo.meses_do_periodo('M11') == (11,)
    assert calculo.meses_do_periodo('xyz') == tuple(range(1, 13))
