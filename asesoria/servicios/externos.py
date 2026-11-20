"""Llamadas síncronas a ms01, ms04 y ms06 por la red backend (``/interno/*``, sin JWT).

- ms01: comisionistas habilitados y con certificación vigente (identidad del catálogo).
- ms04: previsualizar una orden a nombre del cliente y consultar el estado de las firmadas.
- ms06: comisión cobrada por cada orden firmada y su reparto con el comisionista.
"""
import logging
import uuid
from decimal import Decimal

import httpx
from django.conf import settings

log = logging.getLogger(__name__)


class ServicioNoDisponible(Exception):
    """ms01 o ms04 no respondieron (o respondieron 5xx)."""


class OrdenInvalida(Exception):
    """ms04 no acepta la orden (acción deshabilitada, tipo no permitido, datos inválidos)."""

    def __init__(self, mensaje: str, campos: dict | None = None):
        super().__init__(mensaje)
        self.campos = campos or {}


def _cliente(base: str) -> httpx.Client:
    return httpx.Client(base_url=base, timeout=settings.HTTP_TIMEOUT_SEGUNDOS)


def _pedir(base: str, metodo: str, ruta: str, **kwargs) -> httpx.Response:
    try:
        with _cliente(base) as cliente:
            respuesta = cliente.request(metodo, ruta, **kwargs)
    except httpx.HTTPError as exc:
        log.warning('%s %s%s falló: %s', metodo, base, ruta, exc)
        raise ServicioNoDisponible(f'{base} no respondió') from exc
    if respuesta.status_code >= 500:
        raise ServicioNoDisponible(f'{base} respondió {respuesta.status_code}')
    return respuesta


def comisionistas() -> list[dict]:
    """``[{id, nombre, apellido, estado, certificacion: {numero, entidad, vigenteHasta}, desde}]``."""
    return _pedir(settings.MS01_URL, 'GET', '/interno/comisionistas').json()


def comisionista(comisionista_id: uuid.UUID) -> dict | None:
    respuesta = _pedir(settings.MS01_URL, 'GET', f'/interno/comisionistas/{comisionista_id}')
    return respuesta.json() if respuesta.status_code == 200 else None


def nombre_cliente(usuario_id: uuid.UUID) -> str | None:
    """Solo el nombre del cliente (contacto interno de ms01); sin correo ni teléfono."""
    try:
        respuesta = _pedir(settings.MS01_URL, 'GET', f'/interno/usuarios/{usuario_id}/contacto')
    except ServicioNoDisponible:
        return None
    return respuesta.json().get('nombre') if respuesta.status_code == 200 else None


def avatar(usuario_id: uuid.UUID) -> dict | None:
    """``{tipo, color, url}`` del usuario (AUD-232); None si ms01 no responde o no existe.

    El frontend pide la imagen con el JWT de quien la ve; ms01 decide si puede verla.
    """
    try:
        respuesta = _pedir(settings.MS01_URL, 'GET', f'/interno/usuarios/{usuario_id}/avatar')
    except ServicioNoDisponible:
        return None
    if respuesta.status_code != 200:
        return None
    return _json(respuesta) or None


def previsualizar(usuario_id: uuid.UUID, orden: dict) -> dict:
    """Previsualización de ms04 con el saldo y las acciones del cliente."""
    respuesta = _pedir(settings.MS04_URL, 'POST', '/interno/ordenes/previsualizar',
                       json={'usuarioId': str(usuario_id), 'orden': orden})
    if respuesta.status_code != 200:
        cuerpo = _json(respuesta)
        raise OrdenInvalida(cuerpo.get('detail') or cuerpo.get('mensaje') or 'ms04 rechazó la orden',
                            cuerpo.get('errores') or {})
    return respuesta.json()


def estado_ordenes(ids: list[uuid.UUID]) -> dict[str, dict]:
    """``{ordenId: orden de ms04}``; las que ms04 aún no registra no aparecen."""
    if not ids:
        return {}
    respuesta = _pedir(settings.MS04_URL, 'GET', '/interno/ordenes', params={'ids': ','.join(map(str, ids))})
    if respuesta.status_code != 200:
        return {}
    return {fila['orden']['id']: fila['orden'] for fila in respuesta.json()}


def comisiones_ordenes(ids: list[uuid.UUID]) -> dict[str, dict]:
    """``{ordenId: {base, porcentaje, total, parteAccionesUd, parteComisionista}}`` de ms06.

    Solo aparecen las órdenes con alguna ejecución liquidada; si ms06 no responde, ``{}``.
    """
    if not ids:
        return {}
    try:
        respuesta = _pedir(settings.MS06_URL, 'GET', '/interno/comisiones/ordenes',
                           params={'ids': ','.join(map(str, ids))})
    except ServicioNoDisponible:
        return {}
    if respuesta.status_code != 200:
        return {}
    return {str(fila['ordenId']): fila for fila in respuesta.json()}


def decimal(valor) -> Decimal:
    return Decimal(str(valor)) if valor is not None else Decimal('0')


def _json(respuesta: httpx.Response) -> dict:
    try:
        datos = respuesta.json()
    except ValueError:
        return {}
    return datos if isinstance(datos, dict) else {}
