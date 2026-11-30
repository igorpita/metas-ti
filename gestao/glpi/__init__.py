"""Integração (somente leitura) com o GLPI para apurar e conferir resultados."""
import unicodedata

from flask import current_app

from .apuracao import METRICAS, Escopo, apurar, consolidar  # noqa: F401
from .fonte import GLPIIndisponivel  # noqa: F401


def fonte():
    return current_app.extensions['glpi_fonte']


def escopos(equipes):
    """{('equipe', id): Escopo, ('pessoa', id): Escopo} para todas as equipes/pessoas ativas."""
    res = {}
    for e in equipes:
        membros = frozenset(p.glpi_usuario_id for p in e.pessoas if p.ativo and p.glpi_usuario_id)
        res[('equipe', e.id)] = Escopo('equipe', membros=membros, grupos=e.grupos_glpi)
        for p in e.pessoas:
            res[('pessoa', p.id)] = Escopo('pessoa', usuario=p.glpi_usuario_id)
    return res


def escopo_da_meta(meta, todos):
    return todos[('equipe', meta.equipe_id)] if meta.coletiva else todos[('pessoa', meta.pessoa_id)]


def _normalizar(texto):
    texto = unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode().lower()
    return ' '.join(texto.split())


def sugerir_usuario(nome_pessoa, usuarios_glpi):
    """users_id do GLPI com nome mais parecido (todas as palavras do nome da pessoa presentes)."""
    palavras = _normalizar(nome_pessoa).split()
    if not palavras:
        return None
    candidatos = [u for u in usuarios_glpi
                  if u['is_active'] and all(p in _normalizar(f"{u['nome']} {u['name']}").split() for p in palavras)]
    return candidatos[0]['id'] if len(candidatos) == 1 else None
