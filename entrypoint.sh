#!/bin/sh
set -e

DATA_DIR=${DATA_DIR:-/app/data}
PORT=${PORT:-5000}
WORKERS=${WORKERS:-2}

# Aviso: banco da versão 1 presente e banco novo ainda não criado.
if [ -f "$DATA_DIR/metas.db" ] && [ ! -f "$DATA_DIR/gestao_metas.db" ]; then
    echo "AVISO: encontrado $DATA_DIR/metas.db (versão 1) e nenhum gestao_metas.db."
    echo "       Para migrar os dados, rode antes de usar o sistema:"
    echo "       docker exec -it <container> python -m scripts.migrar_v1 --origem $DATA_DIR/metas.db --destino $DATA_DIR/gestao_metas.db"
fi

if [ "${FLASK_DEBUG:-0}" = "1" ]; then
    echo "Modo DESENVOLVIMENTO (servidor Flask, debug ligado)"
    exec env HOST=0.0.0.0 python wsgi.py
fi

echo "Modo PRODUÇÃO (Gunicorn, $WORKERS workers)"
exec gunicorn --bind "0.0.0.0:$PORT" --workers "$WORKERS" --timeout 60 \
    --access-logfile - --error-logfile - wsgi:app
