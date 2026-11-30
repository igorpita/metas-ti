"""Ponto de entrada. Produção: `gunicorn wsgi:app`. Desenvolvimento: `python wsgi.py`."""
import os
from pathlib import Path


def _carregar_env(arquivo=Path(__file__).with_name('.env')):
    """Lê KEY=VALUE de um .env local (se existir). Variáveis já definidas no ambiente têm prioridade."""
    if not arquivo.exists():
        return
    for linha in arquivo.read_text(encoding='utf-8').splitlines():
        linha = linha.strip()
        if not linha or linha.startswith('#') or '=' not in linha:
            continue
        chave, valor = linha.split('=', 1)
        os.environ.setdefault(chave.strip(), valor.strip().strip('"').strip("'"))


_carregar_env()

from gestao import create_app  # noqa: E402

app = create_app()

if __name__ == '__main__':
    debug = os.environ.get('FLASK_DEBUG', '0').lower() in ('1', 'true', 'yes')
    app.run(host=os.environ.get('HOST', '127.0.0.1'), port=int(os.environ.get('PORT', 5000)), debug=debug)
