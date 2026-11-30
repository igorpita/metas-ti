"""Leitura dos chamados direto do banco MySQL do GLPI (somente SELECT).

Configuração por variáveis de ambiente:
    GLPI_DB_HOST, GLPI_DB_PORT (3306), GLPI_DB_NAME (glpi), GLPI_DB_USER, GLPI_DB_PASSWORD
    GLPI_URL                   link dos chamados, ex.: https://servicedesk.oab-ba.org.br
    GLPI_CATEGORIA_INDEVIDA    raiz das categorias que não contam (padrão "0 - Chamado Indevido")
    GLPI_ENTIDADES             entidades consideradas, separadas por vírgula (padrão "0", a entidade da TI;
                               as demais são de outras áreas). Vazio = todas.

Use um usuário MySQL só com SELECT nas tabelas glpi_tickets, glpi_tickets_users, glpi_groups_tickets,
glpi_itilsolutions, glpi_itilcategories, glpi_logs, glpi_users e glpi_groups.
"""
import os
import re
import threading
import time
from datetime import datetime

from .apuracao import Chamado, DadosGLPI, limites_do_mes

LOTE = 1000
CACHE_SEGUNDOS = 300


class GLPIIndisponivel(Exception):
    pass


def configuracao():
    return {
        'host': os.environ.get('GLPI_DB_HOST', '').strip(),
        'port': int(os.environ.get('GLPI_DB_PORT', '3306') or 3306),
        'database': os.environ.get('GLPI_DB_NAME', 'glpi').strip(),
        'user': os.environ.get('GLPI_DB_USER', '').strip(),
        'password': os.environ.get('GLPI_DB_PASSWORD', ''),
        'url': os.environ.get('GLPI_URL', '').strip().rstrip('/'),
        'categoria_indevida': os.environ.get('GLPI_CATEGORIA_INDEVIDA', '0 - Chamado Indevido').strip(),
        'entidades': tuple(int(x) for x in os.environ.get('GLPI_ENTIDADES', '0').split(',') if x.strip().isdigit()),
    }


def _sem_pontuacao(texto):
    """'0. Chamado Indevido' e '0 - Chamado Indevido' viram '0chamadoindevido'."""
    return re.sub(r'[\s.\-–]+', '', texto or '').lower()


def categoria_indevida(completename, raiz):
    """Verdadeiro se a categoria (ou a categoria-raiz dela) for a raiz indevida, ignorando a pontuação da
    numeração, para funcionar antes e depois da renumeração das categorias."""
    return bool(raiz) and _sem_pontuacao(completename.split(' > ')[0]) == _sem_pontuacao(raiz)


class FonteMySQL:
    def __init__(self, cfg=None):
        self.cfg = cfg or configuracao()
        self._cache = {}
        self._trava = threading.Lock()

    @property
    def configurada(self):
        return bool(self.cfg['host'] and self.cfg['user'])

    def _entidade(self):
        """(trecho SQL, parâmetros) que restringe glpi_tickets t às entidades configuradas."""
        ents = self.cfg.get('entidades', (0,))
        if not ents:
            return '', ()
        return f" AND t.entities_id IN ({','.join(['%s'] * len(ents))})", tuple(ents)

    def link_chamado(self, id_):
        return f"{self.cfg['url']}/front/ticket.form.php?id={id_}" if self.cfg['url'] else None

    # ── conexão ───────────────────────────────────────────────────────────
    def _conectar(self):
        if not self.configurada:
            raise GLPIIndisponivel('GLPI não configurado: defina GLPI_DB_HOST, GLPI_DB_USER e GLPI_DB_PASSWORD.')
        try:
            import pymysql
            return pymysql.connect(host=self.cfg['host'], port=self.cfg['port'], user=self.cfg['user'],
                                   password=self.cfg['password'], database=self.cfg['database'],
                                   charset='utf8mb4', connect_timeout=8, read_timeout=60,
                                   cursorclass=pymysql.cursors.DictCursor)
        except Exception as e:  # noqa: BLE001 - mensagem amigável para a tela
            raise GLPIIndisponivel(f'Não foi possível conectar ao banco do GLPI: {e}') from e

    def _consultar(self, con, sql, params=()):
        with con.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()

    def _em_lotes(self, con, sql_com_in, ids):
        """sql_com_in deve conter '{ids}' no lugar da lista do IN."""
        ids = list(ids)
        linhas = []
        for i in range(0, len(ids), LOTE):
            parte = ids[i:i + LOTE]
            linhas += self._consultar(con, sql_com_in.format(ids=','.join(['%s'] * len(parte))), parte)
        return linhas

    # ── cadastros (para os vínculos) ──────────────────────────────────────
    def usuarios(self):
        con = self._conectar()
        try:
            linhas = self._consultar(con, """
                SELECT id, name, firstname, realname, is_active
                FROM glpi_users WHERE is_deleted = 0 ORDER BY realname, firstname, name""")
        finally:
            con.close()
        for u in linhas:
            nome = f"{u['firstname'] or ''} {u['realname'] or ''}".strip()
            u['nome'] = nome or u['name']
        return linhas

    def tecnicos_recentes(self, dias=180):
        """users_id que foram técnicos atribuídos em chamados abertos nos últimos `dias`."""
        sql_ent, p_ent = self._entidade()
        con = self._conectar()
        try:
            linhas = self._consultar(con, f"""
                SELECT DISTINCT tu.users_id FROM glpi_tickets_users tu
                JOIN glpi_tickets t ON t.id = tu.tickets_id
                WHERE tu.type = 2 AND t.is_deleted = 0 AND t.date >= NOW() - INTERVAL %s DAY{sql_ent}""",
                (dias, *p_ent))
        finally:
            con.close()
        return {r['users_id'] for r in linhas}

    def grupos(self):
        con = self._conectar()
        try:
            return self._consultar(con, 'SELECT id, completename FROM glpi_groups ORDER BY completename')
        finally:
            con.close()

    # ── chamados ──────────────────────────────────────────────────────────
    def carregar(self, ano, meses):
        """Chamados necessários para apurar os meses informados. Resultado fica em cache por 5 min."""
        chave = (ano, tuple(sorted(meses)))
        with self._trava:
            em_cache = self._cache.get(chave)
            if em_cache and time.time() - em_cache[0] < CACHE_SEGUNDOS:
                return em_cache[1]
        dados = self._carregar(ano, sorted(meses))
        with self._trava:
            self._cache[chave] = (time.time(), dados)
        return dados

    def limpar_cache(self):
        with self._trava:
            self._cache.clear()

    def _carregar(self, ano, meses):
        inicio, _ = limites_do_mes(ano, meses[0])
        _, fim = limites_do_mes(ano, meses[-1])
        primeiro_fim = limites_do_mes(ano, meses[0])[1]
        campos = """
            t.id, t.name, t.type, t.date AS abertura,
            COALESCE(t.solvedate, t.closedate) AS solucao,
            t.time_to_resolve AS prazo, t.solve_delay_stat AS duracao,
            COALESCE(c.completename, '') AS categoria,
            (SELECT s.users_id FROM glpi_itilsolutions s
              WHERE s.itemtype = 'Ticket' AND s.items_id = t.id AND s.status <> 4
              ORDER BY s.date_creation DESC, s.id DESC LIMIT 1) AS autor
        """
        sql_ent, p_ent = self._entidade()
        con = self._conectar()
        try:
            solucionados = self._consultar(con, f"""
                SELECT {campos}
                FROM glpi_tickets t LEFT JOIN glpi_itilcategories c ON c.id = t.itilcategories_id
                WHERE t.is_deleted = 0 AND t.solvedate >= %s AND t.solvedate < %s{sql_ent}""",
                (inicio, fim, *p_ent))
            # Em aberto em algum fim de mês do período: aberto antes do fim e solucionado depois (ou nunca).
            em_aberto = self._consultar(con, f"""
                SELECT {campos}
                FROM glpi_tickets t LEFT JOIN glpi_itilcategories c ON c.id = t.itilcategories_id
                WHERE t.is_deleted = 0 AND t.date < %s
                  AND (COALESCE(t.solvedate, t.closedate) IS NULL OR COALESCE(t.solvedate, t.closedate) >= %s)
                  {sql_ent}""",
                (fim, primeiro_fim, *p_ent))

            ids = {r['id'] for r in solucionados} | {r['id'] for r in em_aberto}
            tecnicos, grupos = {}, {}
            if ids:
                for r in self._em_lotes(con, """SELECT tickets_id, users_id FROM glpi_tickets_users
                                                WHERE type = 2 AND tickets_id IN ({ids})""", ids):
                    tecnicos.setdefault(r['tickets_id'], set()).add(r['users_id'])
                for r in self._em_lotes(con, """SELECT tickets_id, groups_id FROM glpi_groups_tickets
                                                WHERE type = 2 AND tickets_id IN ({ids})""", ids):
                    grupos.setdefault(r['tickets_id'], set()).add(r['groups_id'])
        finally:
            con.close()

        raiz = self.cfg['categoria_indevida']

        def montar(r):
            g = frozenset(grupos.get(r['id'], ()))
            tec = frozenset(tecnicos.get(r['id'], ()))
            autor, por_atribuicao = r['autor'], False
            if autor is None and r['solucao'] is not None and len(tec) == 1:
                autor, por_atribuicao = next(iter(tec)), True
            return Chamado(
                id=r['id'], titulo=r['name'] or '', tipo=int(r['type'] or 0),
                abertura=_dt(r['abertura']), solucao=_dt(r['solucao']), prazo=_dt(r['prazo']),
                duracao_seg=int(r['duracao']) if r['duracao'] else None,
                categoria=r['categoria'], indevido=categoria_indevida(r['categoria'], raiz),
                autor_solucao=autor, autor_por_atribuicao=por_atribuicao, tecnicos=tec,
                grupos=g)

        return DadosGLPI([montar(r) for r in solucionados], [montar(r) for r in em_aberto])


def _dt(valor):
    if valor is None or isinstance(valor, datetime):
        return valor
    try:
        return datetime.fromisoformat(str(valor))
    except ValueError:
        return None  # datas inválidas do MySQL (0000-00-00)
