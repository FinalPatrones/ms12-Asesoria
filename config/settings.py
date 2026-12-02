"""Configuración de ms12 · Asesoría (escenario 6).

En la VPS: DATABASE_URL y RABBITMQ_URL_CRITICO llegan en ms12.datos.env (inf05,
bases_datos); DJANGO_SECRET_KEY en ms12.env (secretos_servicios, de SECRET_APP); las URL
de ms01 y ms04 las pone inf04. En local, sin ellas, SQLite y servicios en localhost.
"""
import os
from pathlib import Path

import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get('DJANGO_SECRET_KEY', 'django-insecure-solo-desarrollo-local-ms12')
DEBUG = os.environ.get('DJANGO_DEBUG', '1') == '1'
ALLOWED_HOSTS = os.environ.get('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',')

INSTALLED_APPS = [
    'django.contrib.contenttypes',
    'django.contrib.auth',
    'asesoria',
]

# API JSON sin sesiones ni formularios: inf01 autentica (X-Usuario-*) y no hay cookies de ms12.
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.middleware.common.CommonMiddleware',
]

ROOT_URLCONF = 'config.urls'
WSGI_APPLICATION = 'config.wsgi.application'
APPEND_SLASH = False

# db01 PostgreSQL (bd_asesoria). Sin DATABASE_URL, SQLite (local y pruebas).
DATABASES = {
    'default': dj_database_url.config(default=f'sqlite:///{BASE_DIR / "db.sqlite3"}', conn_max_age=600),
}

LANGUAGE_CODE = 'es'
TIME_ZONE = 'UTC'
USE_I18N = False
USE_TZ = True
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Servicios internos (red backend).
MS01_URL = os.environ.get('MS01_URL', 'http://localhost:8101').rstrip('/')
MS04_URL = os.environ.get('MS04_URL', 'http://localhost:8104').rstrip('/')
# Comisión real de las órdenes firmadas (reparto comisionista/cliente, 19-nov).
MS06_URL = os.environ.get('MS06_URL', 'http://localhost:8106').rstrip('/')
HTTP_TIMEOUT_SEGUNDOS = float(os.environ.get('MS12_HTTP_TIMEOUT', '5'))

# Reglas del escenario 6.
# Un plan que el cliente no responde vence (CU-04: "sin respuesta → Expirada").
PLAN_VIGENCIA_HORAS = int(os.environ.get('MS12_PLAN_VIGENCIA_HORAS', '48'))
# Plazo del comisionista para revisar una orden que le envía el cliente (HU-62 CA3).
SOLICITUD_VIGENCIA_HORAS = int(os.environ.get('MS12_SOLICITUD_VIGENCIA_HORAS', '24'))
# Tope de órdenes en el resumen de comisiones del comisionista (UI-COM-06).
COMISIONES_MAXIMO_ORDENES = 1000
# Tope del monto de libre manejo que un inversionista puede autorizar (USD).
MONTO_AUTORIZADO_MAXIMO = int(os.environ.get('MS12_MONTO_AUTORIZADO_MAXIMO', '1000000'))
MENSAJE_LARGO_MAXIMO = 2000
# Salario mínimo mensual de Colombia en USD para el perfil de riesgo (ingresos en salarios
# mínimos). 2026: SMMLV $1.750.905 COP (Decreto 0159 de 2026) / TRM $3.126,08 ≈ USD 560,10.
# Se actualiza por entorno cuando cambien el decreto o la TRM de referencia.
SALARIO_MINIMO_USD = os.environ.get('MS12_SALARIO_MINIMO_USD', '560.10')

# inf02 RabbitMQ. OrdenFirmada la consume ms04 en /critico; el Shovel copia todo a /soporte
# (ms08 y el registro de auditoría de ms09), así que todos los eventos salen por /critico.
_rabbit = {
    clave: os.environ.get(variable, defecto)
    for clave, variable, defecto in (
        ('esquema', 'RABBITMQ_SCHEME', 'amqp'), ('usuario', 'RABBITMQ_USER', 'ms12'),
        ('clave', 'RABBITMQ_PASSWORD', ''), ('host', 'RABBITMQ_HOST', 'localhost'),
        ('puerto', 'RABBITMQ_PORT', '5672'),
    )
}
RABBITMQ_URL_CRITICO = os.environ.get('RABBITMQ_URL_CRITICO') or (
    f"{_rabbit['esquema']}://{_rabbit['usuario']}:{_rabbit['clave']}@{_rabbit['host']}:{_rabbit['puerto']}"
    '/%2Fcritico'
)
RABBITMQ_EXCHANGE = os.environ.get('RABBITMQ_EXCHANGE', 'acciones.eventos')
OUTBOX_LOTE = int(os.environ.get('MS12_OUTBOX_LOTE', '100'))
OUTBOX_INTERVALO_SEGUNDOS = float(os.environ.get('MS12_OUTBOX_INTERVALO', '1'))

# db04 (redis-cache): Pub/Sub usuario.{id} para entregar el chat en vivo por ms13 (/ws).
# Llega en ms12.datos.env (inf05, bases_datos). Vacía: el chat funciona sin entrega en vivo.
REDIS_CACHE_URL = os.environ.get('REDIS_CACHE_URL', '')

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {'simple': {'format': '%(asctime)s %(levelname)s %(name)s %(message)s'}},
    'handlers': {'consola': {'class': 'logging.StreamHandler', 'formatter': 'simple'}},
    'root': {'handlers': ['consola'], 'level': os.environ.get('LOG_LEVEL', 'INFO')},
    'loggers': {'pika': {'level': 'WARNING'}, 'httpx': {'level': 'WARNING'}},
}
