"""Reglas del escenario 6 (RF-10, RF-11, RF-12, RF-32 · CU-04, CU-20, CU-25).

- Un inversionista elige a un comisionista certificado y le autoriza un **monto de libre
  manejo** (USD). Tiene a lo sumo un comisionista a la vez; un comisionista, muchos clientes.
- El comisionista opera **solo** para sus clientes vigentes y cada orden es de **un**
  cliente. Una compra cuyo total estimado (valor + comisión, según ms04) cabe en lo que
  queda del monto se firma de una vez (mandato) y descuenta del monto; si no cabe, se
  convierte en un **plan** que el cliente aprueba o rechaza. Las ventas no consumen el
  monto (no gastan dinero del cliente) y se firman dentro del mandato.
- Un plan aprobado se firma completo (una orden por ítem); sin respuesta en
  ``PLAN_VIGENCIA_HORAS`` vence. Al terminar la asociación, los planes pendientes se cancelan.
- Cada firma publica ``OrdenFirmada`` (ms04 la mete en la saga, AUD-214). Todo queda en la
  bitácora de la asociación y como evento para la auditoría de ms09.
"""
import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from ..estados import TransicionInvalida
from ..models import Asociacion, Bitacora, EventoOutbox, ItemPlan, OrdenFirmada, PerfilComisionista, Plan
from . import externos
from .sobre import crear_sobre

CENTAVO = Decimal('0.01')
LADOS = ('COMPRA', 'VENTA')
TIPOS = ('MARKET', 'LIMIT', 'STOP_LOSS', 'TAKE_PROFIT')


class ReglaAsesoria(Exception):
    """Algo que el escenario no permite. ``estado`` es el código HTTP para la vista."""

    def __init__(self, codigo: str, mensaje: str, estado: int = 409, campos: dict | None = None):
        super().__init__(mensaje)
        self.codigo = codigo
        self.estado = estado
        self.campos = campos or {}


def _evento(tipo: str, datos: dict) -> None:
    sobre = crear_sobre(tipo, timezone.now(), datos)
    EventoOutbox.objects.create(event_id=sobre['eventId'], tipo=tipo, payload=sobre)


def _bitacora(asociacion: Asociacion, actor: uuid.UUID, accion: str, **detalle) -> None:
    Bitacora.objects.create(asociacion=asociacion, actor_id=actor, accion=accion,
                            detalle={k: v for k, v in detalle.items() if v is not None})


def _monto(valor, campo: str = 'montoAutorizado') -> Decimal:
    try:
        monto = Decimal(str(valor)).quantize(CENTAVO)
    except (ArithmeticError, ValueError, TypeError) as exc:
        raise ReglaAsesoria('DATOS_INVALIDOS', f'{campo} debe ser un número', 400, {campo: 'no es un número'}) from exc
    if monto < 0 or monto > settings.MONTO_AUTORIZADO_MAXIMO:
        raise ReglaAsesoria('DATOS_INVALIDOS', f'{campo} fuera de rango', 400,
                            {campo: f'entre 0 y {settings.MONTO_AUTORIZADO_MAXIMO}'})
    return monto


def _datos_asociacion(a: Asociacion) -> dict:
    return {'asociacionId': str(a.id), 'inversionistaId': str(a.inversionista_id),
            'usuarioId': str(a.inversionista_id), 'comisionistaId': str(a.comisionista_id)}


# ---------------------------------------------------------------- asociación

def vigente_de_inversionista(inversionista: uuid.UUID) -> Asociacion | None:
    return Asociacion.objects.filter(inversionista_id=inversionista, estado=Asociacion.Estado.VIGENTE).first()


def vigente_con_cliente(comisionista: uuid.UUID, cliente: uuid.UUID) -> Asociacion | None:
    """Autorización por objeto (AUD-224): el comisionista solo llega a sus clientes vigentes."""
    return Asociacion.objects.filter(comisionista_id=comisionista, inversionista_id=cliente,
                                     estado=Asociacion.Estado.VIGENTE).first()


def elegir(inversionista: uuid.UUID, comisionista: uuid.UUID, monto) -> Asociacion:
    if inversionista == comisionista:
        raise ReglaAsesoria('DATOS_INVALIDOS', 'No puede ser su propio comisionista', 400)
    autorizado = _monto(monto)
    if externos.comisionista(comisionista) is None:
        raise ReglaAsesoria('COMISIONISTA_NO_DISPONIBLE', 'El comisionista no existe o no tiene certificación vigente',
                            404)
    perfil = PerfilComisionista.objects.filter(usuario_id=comisionista).first()
    if perfil is not None and not perfil.acepta_clientes:
        raise ReglaAsesoria('NO_ACEPTA_CLIENTES', 'El comisionista no está recibiendo clientes nuevos')
    try:
        with transaction.atomic():
            a = Asociacion.objects.create(inversionista_id=inversionista, comisionista_id=comisionista,
                                          monto_autorizado=autorizado)
            _bitacora(a, inversionista, 'ASOCIACION_CREADA', montoAutorizado=str(autorizado))
            _evento('AsociacionCreada', {**_datos_asociacion(a), 'montoAutorizado': str(autorizado)})
    except IntegrityError as exc:
        raise ReglaAsesoria('YA_TIENE_COMISIONISTA',
                            'Ya tiene un comisionista; termine esa asociación para elegir otro') from exc
    return a


def cambiar_monto(asociacion: Asociacion, inversionista: uuid.UUID, monto) -> Asociacion:
    nuevo = _monto(monto)
    with transaction.atomic():
        a = Asociacion.objects.select_for_update().get(pk=asociacion.pk)
        anterior = a.monto_autorizado
        a.monto_autorizado = nuevo
        a.save(update_fields=['monto_autorizado'])
        _bitacora(a, inversionista, 'MONTO_CAMBIADO', anterior=str(anterior), nuevo=str(nuevo))
        _evento('MandatoActualizado', {**_datos_asociacion(a), 'montoAnterior': str(anterior),
                                       'montoAutorizado': str(nuevo)})
    return a


def terminar(asociacion: Asociacion, actor: uuid.UUID, motivo: str) -> Asociacion:
    with transaction.atomic():
        a = Asociacion.objects.select_for_update().get(pk=asociacion.pk)
        if a.estado != Asociacion.Estado.VIGENTE:
            raise ReglaAsesoria('YA_TERMINADA', 'La asociación ya terminó')
        ahora = timezone.now()
        a.estado = Asociacion.Estado.TERMINADA
        a.terminada_en = ahora
        a.terminada_por = actor
        a.motivo_fin = motivo[:300]
        a.save(update_fields=['estado', 'terminada_en', 'terminada_por', 'motivo_fin'])
        cancelados = a.planes.filter(estado=Plan.Estado.PENDIENTE).update(
            estado=Plan.Estado.CANCELADO, respondido_en=ahora, motivo_rechazo='Asociación terminada')
        _bitacora(a, actor, 'ASOCIACION_TERMINADA', motivo=motivo or None, planesCancelados=cancelados)
        _evento('AsociacionTerminada', {**_datos_asociacion(a), 'terminadaPor': str(actor), 'motivo': motivo or None})
    return a


# ---------------------------------------------------------------- órdenes y planes

def leer_orden(datos: dict) -> dict:
    """Valida lo mínimo antes de ir a ms04 y lo deja con el formato de su ``SolicitudOrden``."""
    errores = {}
    ticker = str(datos.get('ticker') or '').strip().upper()
    if not ticker or len(ticker) > 10:
        errores['ticker'] = 'obligatorio, hasta 10 caracteres'
    lado = datos.get('lado')
    if lado not in LADOS:
        errores['lado'] = 'COMPRA o VENTA'
    tipo = datos.get('tipo') or 'MARKET'
    if tipo not in TIPOS:
        errores['tipo'] = ' | '.join(TIPOS)
    try:
        cantidad = Decimal(str(datos.get('cantidad')))
        if cantidad != cantidad.to_integral_value() or not 1 <= cantidad <= 100000:
            raise ValueError
    except (ArithmeticError, ValueError, TypeError):
        errores['cantidad'] = 'acciones enteras de 1 a 100000'
        cantidad = None
    if errores:
        raise ReglaAsesoria('DATOS_INVALIDOS', 'Orden inválida', 400, errores)
    orden = {'ticker': ticker, 'lado': lado, 'tipo': tipo, 'cantidad': int(cantidad), 'confirmarEncolado': True}
    for campo in ('precioLimite', 'precioStop'):
        if datos.get(campo) not in (None, ''):
            orden[campo] = str(datos[campo])
    return orden


def _previsualizar(cliente: uuid.UUID, orden: dict) -> dict:
    try:
        vista = externos.previsualizar(cliente, orden)
    except externos.OrdenInvalida as exc:
        raise ReglaAsesoria('ORDEN_INVALIDA', str(exc), 422, exc.campos) from exc
    if not vista.get('suficiente', False):
        recurso = 'saldo' if orden['lado'] == 'COMPRA' else 'acciones'
        raise ReglaAsesoria('FONDOS_INSUFICIENTES', f'El cliente no tiene {recurso} suficientes para esta orden', 409,
                            {'disponible': str(vista.get('disponible'))})
    return vista


def _firmar(a: Asociacion, comisionista: uuid.UUID, orden: dict, vista: dict, origen: str,
            plan: Plan | None = None, orden_id: uuid.UUID | None = None) -> OrdenFirmada:
    total = externos.decimal(vista.get('totalEstimado')).quantize(CENTAVO)
    firmada = OrdenFirmada.objects.create(
        orden_id=orden_id or uuid.uuid4(), asociacion=a, origen=origen, plan=plan, ticker=vista['ticker'],
        mercado_codigo=vista['mercadoCodigo'], lado=orden['lado'], tipo_orden=orden['tipo'],
        cantidad=orden['cantidad'], precio_limite=orden.get('precioLimite'), total_estimado=total)
    _evento('OrdenFirmada', {
        **_datos_asociacion(a), 'ordenId': str(firmada.orden_id), 'comisionistaId': str(comisionista),
        'ticker': firmada.ticker, 'mercadoCodigo': firmada.mercado_codigo, 'lado': firmada.lado,
        'tipoOrden': firmada.tipo_orden, 'cantidad': str(firmada.cantidad),
        'precioLimite': orden.get('precioLimite'), 'precioStop': orden.get('precioStop'),
        'totalEstimado': str(total), 'origen': origen, 'planId': str(plan.id) if plan else None,
    })
    _bitacora(a, comisionista, 'ORDEN_FIRMADA', ordenId=str(firmada.orden_id), origen=origen, ticker=firmada.ticker,
              lado=firmada.lado, cantidad=str(firmada.cantidad), totalEstimado=str(total),
              planId=str(plan.id) if plan else None)
    return firmada


def operar(asociacion: Asociacion, comisionista: uuid.UUID, datos: dict) -> tuple[str, OrdenFirmada | Plan]:
    """La orden del comisionista para un cliente: ``('FIRMADA', orden)`` dentro del monto o
    ``('PLAN', plan)`` si lo excede."""
    orden = leer_orden(datos)
    vista = _previsualizar(asociacion.inversionista_id, orden)
    total = externos.decimal(vista.get('totalEstimado')).quantize(CENTAVO)
    with transaction.atomic():
        a = Asociacion.objects.select_for_update().get(pk=asociacion.pk)
        if a.estado != Asociacion.Estado.VIGENTE:
            raise ReglaAsesoria('SIN_ASOCIACION', 'La asociación terminó', 404)
        if orden['lado'] == 'VENTA' or total <= a.disponible:
            if orden['lado'] == 'COMPRA':
                a.monto_usado += total
                a.save(update_fields=['monto_usado'])
            return 'FIRMADA', _firmar(a, comisionista, orden, vista, OrdenFirmada.Origen.MANDATO)
        titulo = f"{'Compra' if orden['lado'] == 'COMPRA' else 'Venta'} de {orden['cantidad']} {vista['ticker']}"
        plan = _crear_plan(a, comisionista, titulo, str(datos.get('justificacion') or ''), [(orden, vista)],
                           motivo=f'Supera el monto disponible (USD {a.disponible})')
        return 'PLAN', plan


def _crear_plan(a: Asociacion, comisionista: uuid.UUID, titulo: str, justificacion: str,
                items: list[tuple[dict, dict]], motivo: str | None = None) -> Plan:
    total = sum((externos.decimal(v.get('totalEstimado')) for _, v in items), Decimal('0')).quantize(CENTAVO)
    plan = Plan.objects.create(asociacion=a, titulo=titulo[:120], justificacion=justificacion[:2000],
                               total_estimado=total,
                               vence_en=timezone.now() + timedelta(hours=settings.PLAN_VIGENCIA_HORAS))
    for orden, vista in items:
        ItemPlan.objects.create(plan=plan, ticker=vista['ticker'], mercado_codigo=vista['mercadoCodigo'],
                                lado=orden['lado'], tipo_orden=orden['tipo'], cantidad=orden['cantidad'],
                                precio_limite=orden.get('precioLimite'),
                                total_estimado=externos.decimal(vista.get('totalEstimado')).quantize(CENTAVO))
    _bitacora(a, comisionista, 'PLAN_CREADO', planId=str(plan.id), totalEstimado=str(total), items=len(items),
              motivo=motivo)
    _evento('PlanCreado', {**_datos_asociacion(a), 'planId': str(plan.id), 'titulo': plan.titulo,
                           'totalEstimado': str(total), 'items': len(items), 'venceEn': plan.vence_en.isoformat()})
    return plan


def crear_plan(asociacion: Asociacion, comisionista: uuid.UUID, datos: dict) -> Plan:
    titulo = str(datos.get('titulo') or '').strip()
    items = datos.get('items')
    errores = {}
    if not 3 <= len(titulo) <= 120:
        errores['titulo'] = 'de 3 a 120 caracteres'
    if not isinstance(items, list) or not 1 <= len(items) <= 10:
        errores['items'] = 'de 1 a 10 órdenes'
    if errores:
        raise ReglaAsesoria('DATOS_INVALIDOS', 'Plan inválido', 400, errores)
    leidas = []
    for n, item in enumerate(items):
        if not isinstance(item, dict):
            raise ReglaAsesoria('DATOS_INVALIDOS', 'Plan inválido', 400, {f'items[{n}]': 'debe ser un objeto'})
        orden = leer_orden(item)
        leidas.append((orden, _previsualizar(asociacion.inversionista_id, orden)))
    with transaction.atomic():
        a = Asociacion.objects.select_for_update().get(pk=asociacion.pk)
        if a.estado != Asociacion.Estado.VIGENTE:
            raise ReglaAsesoria('SIN_ASOCIACION', 'La asociación terminó', 404)
        return _crear_plan(a, comisionista, titulo, str(datos.get('justificacion') or ''), leidas)


def vencer_planes(planes) -> int:
    """Pasa a EXPIRADO los pendientes cuyo plazo pasó (se llama al leerlos).

    Barrido en lote: la transición ``vencer`` del patrón State lleva PENDIENTE → EXPIRADO,
    y este ``update`` la aplica de una vez a todos los vencidos sin recorrerlos uno por uno.
    """
    return planes.filter(estado=Plan.Estado.PENDIENTE, vence_en__lte=timezone.now()).update(
        estado=Plan.Estado.EXPIRADO, respondido_en=timezone.now())


def _transicionar(plan: Plan, metodo: str, efecto, exigir_vigente: bool = True) -> Plan:
    """Aplica una transición del patrón State sobre el plan dentro de su transacción.

    - Vence primero el plan si se le pasó el plazo (fuera de la transacción que fallaría).
    - Exige la asociación vigente (regla de la relación, no del estado del plan).
    - Delega en ``Plan.<metodo>`` (aprobar/rechazar/retirar/cancelar), que valida la
      transición con el objeto de estado y aplica ``efecto`` si es válida.
    - Traduce ``TransicionInvalida`` al ``ReglaAsesoria`` de siempre para la vista.
    """
    vencer_planes(Plan.objects.filter(pk=plan.pk))
    with transaction.atomic():
        p = Plan.objects.select_for_update().select_related('asociacion').get(pk=plan.pk)
        if exigir_vigente and p.asociacion.estado != Asociacion.Estado.VIGENTE:
            raise ReglaAsesoria('SIN_ASOCIACION', 'La asociación terminó')
        try:
            getattr(p, metodo)(efecto)
        except TransicionInvalida as exc:
            raise ReglaAsesoria(exc.codigo, str(exc)) from exc
    return p


def aprobar(plan: Plan, inversionista: uuid.UUID) -> Plan:
    """El cliente aprueba con un clic: cada ítem sale como orden firmada por su comisionista."""
    def firmar_items(p: Plan) -> None:
        a = p.asociacion
        for item in p.items.all():
            orden = {'ticker': item.ticker, 'lado': item.lado, 'tipo': item.tipo_orden, 'cantidad': int(item.cantidad),
                     'precioLimite': str(item.precio_limite) if item.precio_limite is not None else None}
            vista = {'ticker': item.ticker, 'mercadoCodigo': item.mercado_codigo,
                     'totalEstimado': str(item.total_estimado)}
            item.orden_id = uuid.uuid4()
            item.save(update_fields=['orden_id'])
            _firmar(a, a.comisionista_id, orden, vista, OrdenFirmada.Origen.PLAN, plan=p, orden_id=item.orden_id)
        p.respondido_en = timezone.now()
        p.save(update_fields=['estado', 'respondido_en'])
        _bitacora(a, inversionista, 'PLAN_APROBADO', planId=str(p.id))
        _evento('PlanAprobado', {**_datos_asociacion(a), 'planId': str(p.id), 'totalEstimado': str(p.total_estimado)})

    return _transicionar(plan, 'aprobar', firmar_items)


def rechazar(plan: Plan, inversionista: uuid.UUID, motivo: str) -> Plan:
    def marcar_rechazo(p: Plan) -> None:
        p.respondido_en = timezone.now()
        p.motivo_rechazo = motivo[:300]
        p.save(update_fields=['estado', 'respondido_en', 'motivo_rechazo'])
        _bitacora(p.asociacion, inversionista, 'PLAN_RECHAZADO', planId=str(p.id), motivo=motivo or None)
        _evento('PlanRechazado', {**_datos_asociacion(p.asociacion), 'planId': str(p.id), 'motivo': motivo or None})

    return _transicionar(plan, 'rechazar', marcar_rechazo)


def retirar(plan: Plan, comisionista: uuid.UUID) -> Plan:
    """El comisionista retira un plan que el cliente aún no responde."""
    def marcar_retiro(p: Plan) -> None:
        p.respondido_en = timezone.now()
        p.motivo_rechazo = 'Retirado por el comisionista'
        p.save(update_fields=['estado', 'respondido_en', 'motivo_rechazo'])
        _bitacora(p.asociacion, comisionista, 'PLAN_RETIRADO', planId=str(p.id))

    return _transicionar(plan, 'retirar', marcar_retiro)
