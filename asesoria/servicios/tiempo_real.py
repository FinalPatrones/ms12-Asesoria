"""Entrega en vivo del chat (escenario 6) por db04 → ms13 → ``/ws``.

Cada mensaje nuevo se publica en el canal Pub/Sub ``usuario.{id}`` de db04 (redis-cache)
del inversionista y del comisionista, como ``{"tipo": "chat.mensaje", "datos": …}``. ms13
reenvía tal cual a los sockets abiertos de cada uno (igual que los avisos de ms08). Es un
dato efímero, no un evento de negocio: el historial queda en la base de ms12 y no pasa por
RabbitMQ. Si db04 no está configurada o no responde, el mensaje igual queda guardado y el
frontend lo trae con su consulta de respaldo.
"""
import json
import logging
from functools import lru_cache

from django.conf import settings

log = logging.getLogger(__name__)

TIPO_CHAT = 'chat.mensaje'


@lru_cache(maxsize=1)
def _cliente_para(url: str):
    import redis  # pylint: disable=import-outside-toplevel
    return redis.Redis.from_url(url, socket_timeout=1, socket_connect_timeout=1)


def _redis():
    """Cliente de db04 (uno por URL); None si ``REDIS_CACHE_URL`` no está configurada."""
    return _cliente_para(settings.REDIS_CACHE_URL) if settings.REDIS_CACHE_URL else None


def sobre_chat(asociacion, mensaje: dict) -> str:
    """Mensaje para ``usuario.{id}``: el mensaje del chat con la asociación y sus dos partes."""
    datos = {**mensaje, 'asociacionId': str(asociacion.id),
             'inversionistaId': str(asociacion.inversionista_id),
             'comisionistaId': str(asociacion.comisionista_id)}
    return json.dumps({'tipo': TIPO_CHAT, 'datos': datos}, ensure_ascii=False)


def publicar(usuario, tipo: str, datos: dict) -> bool:
    """Aviso en vivo a un usuario (revisiones y perfil de inversión); False si no llegó."""
    cliente = _redis()
    if cliente is None:
        return False
    try:
        cliente.publish(f'usuario.{usuario}', json.dumps({'tipo': tipo, 'datos': datos}, ensure_ascii=False))
    except Exception as exc:  # pylint: disable=broad-exception-caught
        # El cambio ya quedó guardado; el frontend lo ve en su próxima consulta.
        log.warning('No se pudo publicar %s en usuario.%s: %s', tipo, usuario, exc)
        return False
    return True


def publicar_mensaje(asociacion, mensaje: dict) -> int:
    """Publica el mensaje a las dos partes; devuelve a cuántos canales llegó (0 si no hay db04)."""
    cliente = _redis()
    if cliente is None:
        return 0
    cuerpo = sobre_chat(asociacion, mensaje)
    entregados = 0
    for usuario in (asociacion.inversionista_id, asociacion.comisionista_id):
        try:
            cliente.publish(f'usuario.{usuario}', cuerpo)
            entregados += 1
        except Exception as exc:  # pylint: disable=broad-exception-caught
            # Cualquier fallo de db04 deja el mensaje guardado: el frontend lo recupera.
            log.warning('No se pudo publicar el chat en usuario.%s: %s', usuario, exc)
    return entregados
