"""Publicador del outbox de ms12 hacia ``/critico`` (mismo patrón que ms05 y ms09).

Publica en ``acciones.eventos`` con la clave de enrutamiento = tipo del evento y marca la
fila como publicada **después** del confirm. ``OrdenFirmada`` la consume ms04 (AUD-214);
el Shovel copia todo a ``/soporte`` para ms08 y el registro de auditoría de ms09.
"""
import logging

import pika
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..models import EventoOutbox
from .sobre import serializar

log = logging.getLogger(__name__)


def conectar() -> pika.BlockingConnection:
    parametros = pika.URLParameters(settings.RABBITMQ_URL_CRITICO)
    parametros.heartbeat = 60
    parametros.blocked_connection_timeout = 30
    return pika.BlockingConnection(parametros)


def publicar_pendientes(canal, lote: int) -> int:
    """Publica hasta ``lote`` eventos pendientes y devuelve cuántos quedaron publicados."""
    publicados = 0
    error = None
    with transaction.atomic():
        pendientes = (EventoOutbox.objects.select_for_update(skip_locked=True)
                      .filter(publicado_en__isnull=True).order_by('creado_en')[:lote])
        for evento in pendientes:
            try:
                canal.basic_publish(
                    exchange=settings.RABBITMQ_EXCHANGE,
                    routing_key=evento.tipo,
                    body=serializar(evento.payload),
                    properties=pika.BasicProperties(
                        message_id=str(evento.event_id),
                        type=evento.tipo,
                        content_type='application/json',
                        delivery_mode=pika.DeliveryMode.Persistent,
                    ),
                    mandatory=True,
                )
            except Exception as exc:
                error = exc
                break
            evento.publicado_en = timezone.now()
            evento.save(update_fields=['publicado_en'])
            publicados += 1
            log.info('Publicado %s %s', evento.tipo, evento.event_id)
    if error is not None:
        raise error
    return publicados
