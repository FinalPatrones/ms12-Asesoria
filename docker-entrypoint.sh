#!/bin/sh
# Entrypoint de ms12. Aplica las migraciones de db01 (bd_asesoria) y luego ejecuta el
# comando recibido: gunicorn (web) o el publicador del outbox.
set -e
# Solo el servicio web migra (MS12_MIGRAR=1 en inf04), para no correr migraciones en paralelo.
if [ "${MS12_MIGRAR:-0}" = "1" ]; then
  echo "ms12: aplicando migraciones…"
  python manage.py migrate --noinput
fi
exec "$@"
