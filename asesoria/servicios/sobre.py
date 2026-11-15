"""Sobre plano de los eventos que publica ms12 (el mismo contrato de ms01, ms04 y ms09)."""
import json
import uuid
from datetime import UTC, datetime

PRODUCTOR = 'ms12'
VERSION = 1
CAMPOS_SOBRE = ('eventId', 'tipo', 'version', 'ocurridoEn', 'productor')


def iso(momento: datetime) -> str:
    return momento.astimezone(UTC).isoformat(timespec='microseconds').replace('+00:00', 'Z')


def crear_sobre(tipo: str, ocurrido_en: datetime, datos: dict, event_id: uuid.UUID | None = None) -> dict:
    sobre = {
        'eventId': str(event_id or uuid.uuid4()),
        'tipo': tipo,
        'version': VERSION,
        'ocurridoEn': iso(ocurrido_en),
        'productor': PRODUCTOR,
    }
    sobre.update({k: v for k, v in datos.items() if k not in CAMPOS_SOBRE and v is not None})
    return sobre


def serializar(sobre: dict) -> bytes:
    return json.dumps(sobre, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
