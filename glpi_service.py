import urllib.request
import urllib.parse
import urllib.error
import json
import os
import ssl
import calendar

# Mapeia o id da equipe no Metas TI para um trecho do nome do grupo no GLPI
GROUP_SEARCH_MAP = {
    'n1': 'N1',
    'field': 'FIELD',
    'n2infra': 'INFRAESTRUTURA',
    'n2sis': 'SISTEMAS',
    'sub': 'SUB'
}

# IDs de "search options" de Ticket no GLPI
FIELD_SOLVEDATE = '17'          # Data de solução
FIELD_TECH = '5'                # Técnico atribuído (users_id_assign)
FIELD_GROUP = '8'               # Grupo atribuído (groups_id_assign)
FIELD_TYPE = '14'               # Tipo (1 = Incidente)
FIELD_IS_LATE = '82'            # Tempo para solução excedido (SLA estourado)
FIELD_SOLVE_DELAY = '154'       # Tempo de solução (segundos)

PAGE_SIZE = 500


class GLPIError(Exception):
    """Falha ao consultar o GLPI (não configurado, sem sessão ou erro de API)."""


def _verify_ssl_enabled():
    return os.environ.get('GLPI_VERIFY_SSL', '1').strip().lower() not in ('0', 'false', 'no', 'nao', 'não')


class GLPIService:
    def __init__(self, url="", app_token="", user_token=""):
        self.raw_url = (url or "").strip()
        self.app_token = (app_token or "").strip()
        self.user_token = (user_token or "").strip()
        self.session_token = None
        self.active_base_url = self._normalize_url(self.raw_url)
        self._cache = {}
        self._session_error = None

    def is_configured(self):
        return bool(self.raw_url and self.app_token and self.user_token)

    def _normalize_url(self, raw):
        if not raw:
            return ""
        url = raw.rstrip("/")
        if url.endswith(".php") or "/v2" in url:
            return url
        return f"{url}/api.php"

    def _get_url_candidates(self):
        """Gera lista de URLs de endpoints candidatas para suportar GLPI 11.0.8 (api.php), v2.3.0 e legacy (apirest.php)."""
        if not self.raw_url:
            return []

        base = self.raw_url.rstrip("/")
        root_domain = base
        if "/api.php" in base:
            root_domain = base.split("/api.php")[0]
        elif "/apirest.php" in base:
            root_domain = base.split("/apirest.php")[0]

        candidates = [
            base,
            f"{root_domain}/api.php",
            f"{root_domain}/api.php/v2.3.0",
            f"{root_domain}/apirest.php"
        ]
        if base.endswith("apirest.php"):
            candidates = [
                f"{root_domain}/api.php",
                f"{root_domain}/api.php/v2.3.0",
                base
            ]

        seen = set()
        result = []
        for c in candidates:
            if c and c not in seen:
                seen.add(c)
                result.append(c)
        return result

    def _ssl_context(self):
        ctx = ssl.create_default_context()
        if not _verify_ssl_enabled():
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        return ctx

    def _make_request(self, base_url, endpoint, headers=None, method="GET", body=None):
        if not headers:
            headers = {}
        if self.app_token:
            headers["App-Token"] = self.app_token
        headers["Content-Type"] = "application/json"

        if self.session_token:
            headers["Session-Token"] = self.session_token

        clean_endpoint = endpoint.lstrip("/")
        full_url = f"{base_url}/{clean_endpoint}"

        data = json.dumps(body).encode("utf-8") if body else None
        req = urllib.request.Request(full_url, data=data, headers=headers, method=method)

        with urllib.request.urlopen(req, context=self._ssl_context(), timeout=15) as response:
            res_body = response.read().decode("utf-8")
            return json.loads(res_body) if res_body else None

    def init_session(self):
        if not self.is_configured():
            return False, "Configurações do GLPI incompletas (URL, App-Token ou User-Token ausentes)."

        candidates = self._get_url_candidates()
        last_error = "Não foi possível conectar ao servidor GLPI."

        for base_url in candidates:
            try:
                headers = {}
                if self.user_token.startswith("Basic ") or self.user_token.startswith("user_token "):
                    headers["Authorization"] = self.user_token
                else:
                    headers["Authorization"] = f"user_token {self.user_token}"

                res = self._make_request(base_url, "initSession", headers=headers, method="GET")
                if isinstance(res, dict) and "session_token" in res:
                    self.session_token = res["session_token"]
                    self.active_base_url = base_url
                    return True, f"Sessão GLPI iniciada com sucesso via {base_url}!"
                elif isinstance(res, dict) and "message" in res:
                    last_error = res["message"]
            except urllib.error.HTTPError as e:
                try:
                    err_json = json.loads(e.read().decode('utf-8'))
                    if isinstance(err_json, list) and len(err_json) > 1:
                        last_error = str(err_json[1])
                    elif isinstance(err_json, dict):
                        last_error = err_json.get('message') or str(e)
                    else:
                        last_error = str(e)
                except Exception:
                    last_error = f"HTTP {e.code}: {e.reason}"
            except ssl.SSLError as e:
                last_error = (f"Erro de certificado SSL ({e}). Se o GLPI usa certificado interno/autoassinado, "
                              "defina GLPI_VERIFY_SSL=0 no ambiente.")
            except urllib.error.URLError as e:
                if isinstance(e.reason, ssl.SSLError):
                    last_error = (f"Erro de certificado SSL ({e.reason}). Se o GLPI usa certificado interno/autoassinado, "
                                  "defina GLPI_VERIFY_SSL=0 no ambiente.")
                else:
                    last_error = str(e)
            except Exception as e:
                last_error = str(e)

        return False, f"Falha ao conectar no GLPI ({last_error}). Verifique a URL, App-Token e User-Token."

    def kill_session(self):
        if self.session_token and self.active_base_url:
            try:
                self._make_request(self.active_base_url, "killSession", method="GET")
            except Exception:
                pass
            self.session_token = None

    def ensure_session(self):
        """Abre a sessão uma única vez; levanta GLPIError se não for possível."""
        if self.session_token:
            return
        if self._session_error:
            raise GLPIError(self._session_error)
        ok, msg = self.init_session()
        if not ok:
            self._session_error = msg
            raise GLPIError(msg)

    # ------------------------------------------------------------------ cadastros

    def get_groups(self):
        """Retorna os grupos cadastrados no GLPI. Levanta GLPIError se não for possível consultar."""
        self.ensure_session()
        try:
            res = self._make_request(self.active_base_url, "Group?range=0-500", method="GET")
        except Exception as e:
            raise GLPIError(f"Erro ao buscar grupos do GLPI: {e}")
        if not isinstance(res, list):
            return []
        return [{"id": str(g.get("id")), "name": g.get("name"),
                 "completename": g.get("completename") or g.get("name")} for g in res]

    def get_technicians(self):
        """Retorna os usuários do GLPI. Levanta GLPIError se não for possível consultar."""
        self.ensure_session()
        try:
            res = self._make_request(self.active_base_url, "User?range=0-1000&is_active=1", method="GET")
        except Exception as e:
            raise GLPIError(f"Erro ao buscar técnicos do GLPI: {e}")
        if not isinstance(res, list):
            return []
        result = []
        for u in res:
            full_name = f"{u.get('firstname') or ''} {u.get('realname') or ''}".strip()
            result.append({"id": str(u.get("id")), "name": full_name or u.get("name"), "username": u.get("name")})
        return result

    def get_group_member_ids(self, glpi_group_id):
        """Retorna os IDs (str) dos usuários membros de um grupo do GLPI."""
        self.ensure_session()
        try:
            res = self._make_request(self.active_base_url, f"Group/{glpi_group_id}/Group_User?range=0-1000", method="GET")
        except Exception as e:
            raise GLPIError(f"Erro ao buscar membros do grupo {glpi_group_id} no GLPI: {e}")
        if not isinstance(res, list):
            return set()
        return {str(r.get("users_id")) for r in res if r.get("users_id") is not None}

    def map_groups_to_teams(self, glpi_groups):
        """Associa cada equipe do Metas TI a um grupo do GLPI pelo nome (GROUP_SEARCH_MAP)."""
        mapping = {}
        for team_id, needle in GROUP_SEARCH_MAP.items():
            for g in glpi_groups:
                label = f"{g.get('completename') or ''} {g.get('name') or ''}".upper()
                if needle in label:
                    mapping[team_id] = g["id"]
                    break
        return mapping

    # ------------------------------------------------------------------ tickets

    def _build_criteria(self, start_date, end_date, group_id=None, tech_name=None, is_incident=False, is_late=False):
        params = [
            ('criteria[0][field]', FIELD_SOLVEDATE),
            ('criteria[0][searchtype]', 'morethan'),
            ('criteria[0][value]', start_date),
            ('criteria[1][link]', 'AND'),
            ('criteria[1][field]', FIELD_SOLVEDATE),
            ('criteria[1][searchtype]', 'lessthan'),
            ('criteria[1][value]', end_date),
        ]
        idx = 2

        def add(field, searchtype, value):
            nonlocal idx
            params.append((f'criteria[{idx}][link]', 'AND'))
            params.append((f'criteria[{idx}][field]', field))
            params.append((f'criteria[{idx}][searchtype]', searchtype))
            params.append((f'criteria[{idx}][value]', value))
            idx += 1

        if group_id and str(group_id).lower() not in ('all', 'none', ''):
            group_str = str(group_id)
            if group_str.lower() in GROUP_SEARCH_MAP:
                group_str = GROUP_SEARCH_MAP[group_str.lower()]
            add(FIELD_GROUP, 'contains', group_str)

        if tech_name and str(tech_name).strip() and str(tech_name).lower() not in ('all', 'none'):
            add(FIELD_TECH, 'contains', str(tech_name).strip())

        if is_incident:
            add(FIELD_TYPE, 'equals', '1')

        if is_late:
            add(FIELD_IS_LATE, 'equals', '1')

        return params

    @staticmethod
    def _encode(params):
        return "&".join(f"{k}={urllib.parse.quote(str(v), safe='')}" for k, v in params)

    def _search(self, params, range_start=0, range_end=0):
        query = self._encode(params + [('range', f'{range_start}-{range_end}')])
        try:
            return self._make_request(self.active_base_url, f"search/Ticket?{query}", method="GET")
        except urllib.error.HTTPError as e:
            # GLPI responde 206 (parcial) normalmente; 400/401/500 são erros reais
            raise GLPIError(f"Erro na busca de tickets do GLPI: HTTP {e.code} {e.reason}")
        except Exception as e:
            raise GLPIError(f"Erro na busca de tickets do GLPI: {e}")

    def _count(self, start_date, end_date, **filters):
        cache_key = ('count', start_date, end_date, tuple(sorted((k, str(v)) for k, v in filters.items())))
        if cache_key in self._cache:
            return self._cache[cache_key]

        params = self._build_criteria(start_date, end_date, **filters)
        params += [('forcedisplay[0]', '2')]
        res = self._search(params, 0, 0)
        val = float(res.get("totalcount", 0)) if isinstance(res, dict) else 0.0
        self._cache[cache_key] = val
        return val

    def _avg_solve_minutes(self, start_date, end_date, **filters):
        """Média do tempo de solução (campo 154, em segundos) convertida para minutos."""
        cache_key = ('tma', start_date, end_date, tuple(sorted((k, str(v)) for k, v in filters.items())))
        if cache_key in self._cache:
            return self._cache[cache_key]

        params = self._build_criteria(start_date, end_date, **filters)
        params += [('forcedisplay[0]', '2'), ('forcedisplay[1]', FIELD_SOLVE_DELAY)]

        total_seconds = 0.0
        n = 0
        start = 0
        while True:
            res = self._search(params, start, start + PAGE_SIZE - 1)
            if not isinstance(res, dict):
                break
            rows = res.get("data") or []
            for row in rows:
                raw = row.get(FIELD_SOLVE_DELAY) if isinstance(row, dict) else None
                try:
                    seconds = float(raw)
                except (TypeError, ValueError):
                    continue
                if seconds > 0:
                    total_seconds += seconds
                    n += 1
            totalcount = int(res.get("totalcount", 0) or 0)
            start += PAGE_SIZE
            if not rows or start >= totalcount:
                break

        val = round((total_seconds / n) / 60.0, 1) if n else None
        self._cache[cache_key] = val
        return val

    def calculate_metric(self, metric_type, group_id=None, year=2026, month=0, person_name=None):
        """
        Calcula a métrica consultando a API do GLPI, filtrando por:
        - mês/ano (data de solução, campo 17); `month` é o índice 0-11
        - equipe/grupo do GLPI
        - técnico (nome do colaborador), quando `person_name` é informado

        Retorna float, ou None quando não há base para o cálculo (ex.: nenhum chamado no mês).
        Levanta GLPIError se o GLPI não estiver configurado ou falhar — nunca devolve dado simulado.
        """
        if not self.is_configured():
            raise GLPIError("GLPI não configurado (URL, App-Token e User-Token são obrigatórios).")
        self.ensure_session()

        m_num = max(1, min(12, (month + 1) if isinstance(month, int) else 1))
        year = int(year) if year else 2026
        last_day = calendar.monthrange(year, m_num)[1]
        start_date = f"{year:04d}-{m_num:02d}-01 00:00:00"
        end_date = f"{year:04d}-{m_num:02d}-{last_day:02d} 23:59:59"
        tech = (person_name or '').strip() or None

        if metric_type == 'chamados_resolvidos':
            return self._count(start_date, end_date, group_id=group_id, tech_name=tech)

        if metric_type == 'incidentes':
            return self._count(start_date, end_date, group_id=group_id, tech_name=tech, is_incident=True)

        if metric_type == 'taxa_n1':
            n1_count = self._count(start_date, end_date, group_id='n1')
            if tech:
                # Ficha individual: percentual dos chamados do N1 resolvidos por esse técnico
                tech_count = self._count(start_date, end_date, group_id=group_id, tech_name=tech)
                return round((tech_count / n1_count) * 100.0, 1) if n1_count else None
            # Equipe: % de chamados do N1 em relação ao total da TI
            total = self._count(start_date, end_date, group_id=None)
            return round((n1_count / total) * 100.0, 1) if total else None

        if metric_type == 'sla_cumprido':
            total = self._count(start_date, end_date, group_id=group_id, tech_name=tech)
            if not total:
                return None
            late = self._count(start_date, end_date, group_id=group_id, tech_name=tech, is_late=True)
            return round(((total - late) / total) * 100.0, 1)

        if metric_type == 'tma_minutos':
            return self._avg_solve_minutes(start_date, end_date, group_id=group_id, tech_name=tech)

        raise GLPIError(f"Métrica GLPI desconhecida: {metric_type}")
