"""API de ms12 · Asesoría (escenario 6, AUD-190/213/224).

inf01 publica ``/api/comisionistas/*`` → ``/comisionistas/*`` y ``/api/asesoria/*`` →
``/asesoria/*`` después de validar el JWT con ms01, y entrega ``X-Usuario-Id`` y
``X-Usuario-Roles``. La autorización por objeto vive aquí: el inversionista solo ve su
asociación; el comisionista, solo a sus clientes vigentes (404 si no es suyo, para no
revelar si existe).
"""
import json
import uuid
from collections import defaultdict
from datetime import date, datetime, time
from decimal import Decimal
from functools import wraps

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from .models import (
    Asociacion,
    Bitacora,
    Mensaje,
    OrdenFirmada,
    PerfilComisionista,
    PerfilInversion,
    Plan,
    SolicitudRevision,
)
from .servicios import externos, reglas, riesgo, tiempo_real
from .servicios.sobre import iso

INVERSIONISTA = 'INVERSIONISTA'
COMISIONISTA = 'COMISIONISTA'
LIMITE_MENSAJES = 200


def error(estado: int, codigo: str, mensaje: str, **extra) -> JsonResponse:
    return JsonResponse({'error': codigo, 'mensaje': mensaje, **extra}, status=estado)


def _uuid(valor) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(valor)) if valor else None
    except ValueError:
        return None


def _cuerpo(request) -> dict | None:
    if not request.body:
        return {}
    try:
        datos = json.loads(request.body)
    except (ValueError, UnicodeDecodeError):
        return None
    return datos if isinstance(datos, dict) else None


def autenticado(*roles: str, metodos: tuple[str, ...] = ('GET',)):
    """Exige sesión (401) y alguno de los roles (403); deja ``request.usuario`` y ``request.roles``."""

    def decorador(vista):
        @csrf_exempt
        @wraps(vista)
        def envuelta(request, *args, **kwargs):
            if request.method not in metodos:
                return error(405, 'METODO_NO_PERMITIDO', f'Use {" o ".join(metodos)}')
            usuario = _uuid(request.headers.get('X-Usuario-Id'))
            if usuario is None:
                return error(401, 'NO_AUTENTICADO', 'Falta la sesión.')
            request.usuario = usuario
            request.roles = {r.strip() for r in request.headers.get('X-Usuario-Roles', '').split(',') if r.strip()}
            if roles and not request.roles & set(roles):
                return error(403, 'SIN_PERMISO', f'Solo para: {", ".join(roles)}.')
            if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
                request.datos = _cuerpo(request)
                if request.datos is None:
                    return error(400, 'JSON_INVALIDO', 'El cuerpo no es un objeto JSON.')
            try:
                return vista(request, *args, **kwargs)
            except reglas.ReglaAsesoria as exc:
                return error(exc.estado, exc.codigo, str(exc), **({'errores': exc.campos} if exc.campos else {}))
            except externos.ServicioNoDisponible as exc:
                return error(503, 'SERVICIO_NO_DISPONIBLE', str(exc))
        return envuelta
    return decorador


# ---------------------------------------------------------------- representación

def _dinero(valor) -> str:
    return f'{valor:.2f}'


def perfil_json(perfil: PerfilComisionista | None) -> dict:
    p = perfil or PerfilComisionista()
    return {'titular': p.titular, 'biografia': p.biografia, 'experienciaAnios': p.experiencia_anios,
            'estilo': p.estilo, 'especialidades': p.especialidades, 'mercados': p.mercados, 'idiomas': p.idiomas,
            'aceptaClientes': p.acepta_clientes}


def _estadisticas(ids: list[uuid.UUID]) -> dict[uuid.UUID, dict]:
    por_clientes = dict(Asociacion.objects.filter(comisionista_id__in=ids, estado=Asociacion.Estado.VIGENTE)
                    .values_list('comisionista_id').annotate(n=Count('id')))
    por_ordenes = dict(OrdenFirmada.objects.filter(asociacion__comisionista_id__in=ids)
                   .values_list('asociacion__comisionista_id').annotate(n=Count('orden_id')))
    por_planes = {fila['asociacion__comisionista_id']: fila for fila in Plan.objects
              .filter(asociacion__comisionista_id__in=ids).values('asociacion__comisionista_id')
              .annotate(aprobados=Count('id', filter=Q(estado=Plan.Estado.APROBADO)),
                        respondidos=Count('id', filter=Q(estado__in=[Plan.Estado.APROBADO, Plan.Estado.RECHAZADO])))}
    return {i: {'clientesVigentes': por_clientes.get(i, 0), 'ordenesFirmadas': por_ordenes.get(i, 0),
                'planesAprobados': por_planes.get(i, {}).get('aprobados', 0),
                'planesRespondidos': por_planes.get(i, {}).get('respondidos', 0)} for i in ids}


def comisionista_json(c: dict, perfil: PerfilComisionista | None, estadisticas: dict) -> dict:
    return {'id': c['id'], 'nombre': c['nombre'], 'apellido': c['apellido'], 'certificacion': c.get('certificacion'),
            'desde': c.get('desde'), 'avatar': c.get('avatar'), 'perfil': perfil_json(perfil),
            'estadisticas': estadisticas}


def asociacion_json(a: Asociacion, contraparte: dict | None = None) -> dict:
    datos = {'id': str(a.id), 'inversionistaId': str(a.inversionista_id), 'comisionistaId': str(a.comisionista_id),
             'estado': a.estado, 'montoAutorizado': _dinero(a.monto_autorizado), 'montoUsado': _dinero(a.monto_usado),
             'montoDisponible': _dinero(a.disponible), 'creadaEn': iso(a.creada_en),
             'terminadaEn': iso(a.terminada_en) if a.terminada_en else None}
    if contraparte is not None:
        datos.update(contraparte)
    return datos


def plan_json(p: Plan) -> dict:
    return {'id': str(p.id), 'asociacionId': str(p.asociacion_id),
            'inversionistaId': str(p.asociacion.inversionista_id),
            'comisionistaId': str(p.asociacion.comisionista_id), 'titulo': p.titulo,
            'justificacion': p.justificacion, 'estado': p.estado, 'totalEstimado': _dinero(p.total_estimado),
            'creadoEn': iso(p.creado_en), 'venceEn': iso(p.vence_en),
            'respondidoEn': iso(p.respondido_en) if p.respondido_en else None,
            'motivoRechazo': p.motivo_rechazo or None,
            'items': [{'ticker': i.ticker, 'mercadoCodigo': i.mercado_codigo, 'lado': i.lado, 'tipo': i.tipo_orden,
                       'cantidad': int(i.cantidad),
                       'precioLimite': _dinero(i.precio_limite) if i.precio_limite is not None else None,
                       'totalEstimado': _dinero(i.total_estimado), 'ordenId': str(i.orden_id) if i.orden_id else None}
                      for i in p.items.all()]}


def _comision_json(c: dict | None) -> dict | None:
    """Comisión real de ms06 con dos decimales; null si la orden aún no se ha liquidado.

    ``parteLiquidada`` es lo ya pagado al comisionista y ``liquidacionId`` el pago más reciente
    (HU-66); un ms06 anterior al 28-nov no los manda y la orden queda por liquidar.
    """
    if not c:
        return None
    datos = {clave: _dinero(externos.decimal(c.get(clave)))
             for clave in ('base', 'porcentaje', 'total', 'parteAccionesUd', 'parteComisionista', 'parteLiquidada')}
    datos['liquidacionId'] = str(c['liquidacionId']) if c.get('liquidacionId') else None
    return datos


def estado_liquidacion(comision: dict | None) -> str:
    """``SIN_COBRO`` (sin ejecutar), ``POR_LIQUIDAR``, ``PARCIAL`` o ``LIQUIDADA`` (ya pagada)."""
    if not comision:
        return 'SIN_COBRO'
    pagado = Decimal(comision['parteLiquidada'])
    if pagado <= 0:
        return 'POR_LIQUIDAR'
    return 'LIQUIDADA' if pagado >= Decimal(comision['parteComisionista']) else 'PARCIAL'


def orden_json(o: OrdenFirmada, ms04: dict | None, comision: dict | None = None) -> dict:
    return {'ordenId': str(o.orden_id), 'inversionistaId': str(o.asociacion.inversionista_id),
            'comisionistaId': str(o.asociacion.comisionista_id), 'origen': o.origen,
            'planId': str(o.plan_id) if o.plan_id else None, 'ticker': o.ticker, 'lado': o.lado, 'tipo': o.tipo_orden,
            'cantidad': int(o.cantidad), 'totalEstimado': _dinero(o.total_estimado), 'firmadaEn': iso(o.firmada_en),
            # Estado en ms04 (null si ms04 aún no la registró o no respondió).
            'estado': ms04.get('estado') if ms04 else None, 'motivo': ms04.get('motivo') if ms04 else None,
            'cantidadEjecutada': ms04.get('cantidadEjecutada') if ms04 else None,
            'precioPromedio': ms04.get('precioPromedio') if ms04 else None,
            # Comisión cobrada por ms06 y su reparto (null mientras no se liquide).
            'comision': _comision_json(comision)}


def mensaje_json(m: Mensaje) -> dict:
    return {'id': m.id, 'autorId': str(m.autor_id), 'autorRol': m.autor_rol, 'texto': m.texto,
            'creadoEn': iso(m.creado_en), 'leidoEn': iso(m.leido_en) if m.leido_en else None}


def _no_leidos(asociacion: Asociacion, lector: uuid.UUID) -> int:
    return asociacion.mensajes.filter(leido_en__isnull=True).exclude(autor_id=lector).count()


# ---------------------------------------------------------------- catálogo

@autenticado()
def catalogo(request):
    lista = externos.comisionistas()
    ids = [uuid.UUID(c['id']) for c in lista]
    perfiles = {p.usuario_id: p for p in PerfilComisionista.objects.filter(usuario_id__in=ids)}
    stats = _estadisticas(ids)
    return JsonResponse({'comisionistas': [comisionista_json(c, perfiles.get(uuid.UUID(c['id'])),
                                                             stats[uuid.UUID(c['id'])]) for c in lista]})


@autenticado()
def detalle_comisionista(request, comisionista_id):
    c = externos.comisionista(comisionista_id)
    if c is None:
        return error(404, 'NO_ENCONTRADO', 'El comisionista no existe o no tiene certificación vigente.')
    perfil = PerfilComisionista.objects.filter(usuario_id=comisionista_id).first()
    return JsonResponse(comisionista_json(c, perfil, _estadisticas([comisionista_id])[comisionista_id]))


@autenticado(COMISIONISTA, metodos=('GET', 'PUT'))
def mi_perfil(request):
    perfil, _ = PerfilComisionista.objects.get_or_create(usuario_id=request.usuario)
    if request.method == 'PUT':
        _actualizar_perfil(perfil, request.datos)
    return JsonResponse(perfil_json(perfil))


def _lista_textos(valor, campo: str, errores: dict, maximo: int = 10) -> list[str]:
    if not isinstance(valor, list) or len(valor) > maximo or not all(isinstance(v, str) and 0 < len(v) <= 40
                                                                      for v in valor):
        errores[campo] = f'lista de hasta {maximo} textos de 1 a 40 caracteres'
        return []
    return [v.strip() for v in valor]


def _actualizar_perfil(perfil: PerfilComisionista, d: dict) -> None:
    errores = {}
    titular = str(d.get('titular', perfil.titular)).strip()
    biografia = str(d.get('biografia', perfil.biografia)).strip()
    experiencia = d.get('experienciaAnios', perfil.experiencia_anios)
    estilo = d.get('estilo', perfil.estilo)
    if len(titular) > 120:
        errores['titular'] = 'hasta 120 caracteres'
    if len(biografia) > 2000:
        errores['biografia'] = 'hasta 2000 caracteres'
    if not isinstance(experiencia, int) or isinstance(experiencia, bool) or not 0 <= experiencia <= 60:
        errores['experienciaAnios'] = 'entero de 0 a 60'
    if estilo not in PerfilComisionista.Estilo.values:
        errores['estilo'] = ' | '.join(PerfilComisionista.Estilo.values)
    listas = {campo: _lista_textos(d.get(campo, getattr(perfil, atributo)), campo, errores)
              for campo, atributo in (('especialidades', 'especialidades'), ('mercados', 'mercados'),
                                      ('idiomas', 'idiomas'))}
    acepta = d.get('aceptaClientes', perfil.acepta_clientes)
    if not isinstance(acepta, bool):
        errores['aceptaClientes'] = 'true o false'
    if errores:
        raise reglas.ReglaAsesoria('DATOS_INVALIDOS', 'Perfil inválido', 400, errores)
    perfil.titular, perfil.biografia, perfil.experiencia_anios, perfil.estilo = titular, biografia, experiencia, estilo
    perfil.especialidades, perfil.mercados, perfil.idiomas = (listas['especialidades'], listas['mercados'],
                                                              listas['idiomas'])
    perfil.acepta_clientes = acepta
    perfil.save()


# ---------------------------------------------------------------- inversionista

def _contraparte_comisionista(a: Asociacion) -> dict:
    c = externos.comisionista(a.comisionista_id)
    perfil = PerfilComisionista.objects.filter(usuario_id=a.comisionista_id).first()
    return {'comisionista': comisionista_json(c, perfil, _estadisticas([a.comisionista_id])[a.comisionista_id])
            if c else {'id': str(a.comisionista_id), 'nombre': None, 'apellido': None, 'perfil': perfil_json(perfil)}}


@autenticado(INVERSIONISTA, metodos=('GET', 'PATCH', 'DELETE'))
def mi_asociacion(request):
    a = reglas.vigente_de_inversionista(request.usuario)
    if a is None:
        return error(404, 'SIN_ASOCIACION', 'No tiene comisionista.')
    if request.method == 'PATCH':
        if 'montoAutorizado' not in request.datos:
            return error(400, 'DATOS_INVALIDOS', 'Falta montoAutorizado', errores={'montoAutorizado': 'obligatorio'})
        a = reglas.cambiar_monto(a, request.usuario, request.datos['montoAutorizado'])
    elif request.method == 'DELETE':
        a = reglas.terminar(a, request.usuario, str(request.datos.get('motivo') or '').strip())
        return JsonResponse(asociacion_json(a))
    reglas.vencer_planes(a.planes.all())
    return JsonResponse(asociacion_json(a, {**_contraparte_comisionista(a),
                                            'mensajesNoLeidos': _no_leidos(a, request.usuario),
                                            'planesPendientes': a.planes.filter(estado=Plan.Estado.PENDIENTE).count()}))


@autenticado(INVERSIONISTA, metodos=('POST',))
def elegir(request):
    d = request.datos
    comisionista = _uuid(d.get('comisionistaId'))
    errores = {}
    if comisionista is None:
        errores['comisionistaId'] = 'UUID obligatorio'
    if d.get('aceptaTerminos') is not True:
        errores['aceptaTerminos'] = 'debe aceptar que el comisionista opere con su cuenta'
    if 'montoAutorizado' not in d:
        errores['montoAutorizado'] = 'obligatorio'
    if errores:
        return error(400, 'DATOS_INVALIDOS', 'Datos inválidos', errores=errores)
    a = reglas.elegir(request.usuario, comisionista, d['montoAutorizado'])
    return JsonResponse(asociacion_json(a), status=201)


# ---------------------------------------------------------------- comisionista

def _cliente(request, cliente_id) -> Asociacion:
    a = reglas.vigente_con_cliente(request.usuario, cliente_id)
    if a is None:
        raise reglas.ReglaAsesoria('NO_ENCONTRADO', 'No es su cliente.', 404)
    return a


@autenticado(COMISIONISTA)
def clientes(request):
    lista = Asociacion.objects.filter(comisionista_id=request.usuario, estado=Asociacion.Estado.VIGENTE) \
        .order_by('creada_en')
    return JsonResponse({'clientes': [asociacion_json(a, {
        'clienteNombre': externos.nombre_cliente(a.inversionista_id),
        'clienteAvatar': externos.avatar(a.inversionista_id),
        'mensajesNoLeidos': _no_leidos(a, request.usuario),
        'planesPendientes': a.planes.filter(estado=Plan.Estado.PENDIENTE, vence_en__gt=timezone.now()).count(),
        'ordenesFirmadas': a.ordenes.count()}) for a in lista]})


@autenticado(COMISIONISTA)
def cliente(request, cliente_id):
    a = _cliente(request, cliente_id)
    reglas.vencer_planes(a.planes.all())
    return JsonResponse(asociacion_json(a, {'clienteNombre': externos.nombre_cliente(a.inversionista_id),
                                            'clienteAvatar': externos.avatar(a.inversionista_id),
                                            'mensajesNoLeidos': _no_leidos(a, request.usuario),
                                            'planesPendientes': a.planes.filter(estado=Plan.Estado.PENDIENTE).count()}))


@autenticado(COMISIONISTA, metodos=('POST',))
def operar(request, cliente_id):
    a = _cliente(request, cliente_id)
    resultado, objeto = reglas.operar(a, request.usuario, request.datos)
    cuerpo = {'resultado': resultado}
    if resultado == 'FIRMADA':
        cuerpo['orden'] = orden_json(objeto, None)
    else:
        cuerpo['plan'] = plan_json(objeto)
    a.refresh_from_db()
    cuerpo['asociacion'] = asociacion_json(a)
    return JsonResponse(cuerpo, status=201)


@autenticado(COMISIONISTA, metodos=('POST',))
def nuevo_plan(request, cliente_id):
    a = _cliente(request, cliente_id)
    return JsonResponse(plan_json(reglas.crear_plan(a, request.usuario, request.datos)), status=201)


# ---------------------------------------------------------------- planes, órdenes y bitácora

def _asociaciones_visibles(request):
    """Las del usuario según su rol; ``?cliente=`` (comisionista) o ``?todas=1`` filtran."""
    if COMISIONISTA in request.roles:
        qs = Asociacion.objects.filter(comisionista_id=request.usuario)
        cliente_id = _uuid(request.GET.get('cliente'))
        return qs.filter(inversionista_id=cliente_id) if cliente_id else qs
    if INVERSIONISTA in request.roles:
        qs = Asociacion.objects.filter(inversionista_id=request.usuario)
        return qs if request.GET.get('todas') == '1' else qs.filter(estado=Asociacion.Estado.VIGENTE)
    return Asociacion.objects.none()


@autenticado(INVERSIONISTA, COMISIONISTA)
def planes(request):
    qs = Plan.objects.filter(asociacion__in=_asociaciones_visibles(request))
    reglas.vencer_planes(qs)
    estado = request.GET.get('estado')
    if estado:
        qs = qs.filter(estado=estado)
    qs = qs.select_related('asociacion').prefetch_related('items').order_by('-creado_en')[:100]
    return JsonResponse({'planes': [plan_json(p) for p in qs]})


def _plan_visible(request, plan_id) -> Plan:
    plan = Plan.objects.select_related('asociacion').filter(pk=plan_id,
                                                            asociacion__in=_asociaciones_visibles(request)).first()
    if plan is None:
        raise reglas.ReglaAsesoria('NO_ENCONTRADO', 'El plan no existe.', 404)
    return plan


@autenticado(INVERSIONISTA, metodos=('POST',))
def aprobar(request, plan_id):
    return JsonResponse(plan_json(reglas.aprobar(_plan_visible(request, plan_id), request.usuario)))


@autenticado(INVERSIONISTA, metodos=('POST',))
def rechazar(request, plan_id):
    motivo = str(request.datos.get('motivo') or '').strip()
    return JsonResponse(plan_json(reglas.rechazar(_plan_visible(request, plan_id), request.usuario, motivo)))


@autenticado(COMISIONISTA, metodos=('POST',))
def retirar(request, plan_id):
    return JsonResponse(plan_json(reglas.retirar(_plan_visible(request, plan_id), request.usuario)))


@autenticado(INVERSIONISTA, COMISIONISTA)
def ordenes(request):
    qs = OrdenFirmada.objects.filter(asociacion__in=_asociaciones_visibles(request)).select_related('asociacion') \
        .order_by('-firmada_en')[:100]
    lista = list(qs)
    try:
        estados = externos.estado_ordenes([o.orden_id for o in lista])
    except externos.ServicioNoDisponible:
        estados = {}
    comisiones = externos.comisiones_ordenes([o.orden_id for o in lista])
    return JsonResponse({'ordenes': [orden_json(o, estados.get(str(o.orden_id)), comisiones.get(str(o.orden_id)))
                                     for o in lista]})


@autenticado(INVERSIONISTA, COMISIONISTA)
def bitacora(request):
    qs = Bitacora.objects.filter(asociacion__in=_asociaciones_visibles(request)).order_by('-id')[:200]
    return JsonResponse({'bitacora': [{'id': b.id, 'asociacionId': str(b.asociacion_id), 'actorId': str(b.actor_id),
                                       'accion': b.accion, 'detalle': b.detalle, 'ocurridoEn': iso(b.ocurrido_en)}
                                      for b in qs]})


# ---------------------------------------------------------------- revisión de órdenes (HU-62)

def solicitud_json(s: SolicitudRevision, cliente_nombre: str | None = None) -> dict:
    datos = {'id': str(s.id), 'asociacionId': str(s.asociacion_id),
             'inversionistaId': str(s.asociacion.inversionista_id),
             'comisionistaId': str(s.asociacion.comisionista_id), 'ticker': s.ticker,
             'mercadoCodigo': s.mercado_codigo, 'lado': s.lado, 'tipo': s.tipo_orden, 'cantidad': int(s.cantidad),
             'precioLimite': _dinero(s.precio_limite) if s.precio_limite is not None else None,
             'precioStop': _dinero(s.precio_stop) if s.precio_stop is not None else None,
             'totalEstimado': _dinero(s.total_estimado), 'nota': s.nota_cliente or None, 'estado': s.estado,
             'creadaEn': iso(s.creada_en), 'venceEn': iso(s.vence_en),
             'respondidaEn': iso(s.respondida_en) if s.respondida_en else None,
             'motivoRechazo': s.motivo_rechazo or None, 'ordenId': str(s.orden_id) if s.orden_id else None}
    if cliente_nombre is not None:
        datos['clienteNombre'] = cliente_nombre
    return datos


@autenticado(INVERSIONISTA, COMISIONISTA, metodos=('GET', 'POST'))
def solicitudes(request):
    """GET: las del usuario según su rol (``?estado=``, ``?cliente=``). POST (inversionista):
    envía una orden a revisión de su comisionista."""
    if request.method == 'POST':
        if INVERSIONISTA not in request.roles:
            return error(403, 'SIN_PERMISO', 'Solo el inversionista envía órdenes a revisión.')
        a = reglas.vigente_de_inversionista(request.usuario)
        if a is None:
            return error(404, 'SIN_ASOCIACION', 'No tiene comisionista.')
        return JsonResponse(solicitud_json(reglas.solicitar_revision(a, request.usuario, request.datos)), status=201)
    qs = SolicitudRevision.objects.filter(asociacion__in=_asociaciones_visibles(request))
    reglas.vencer_solicitudes(qs)
    estado = request.GET.get('estado')
    if estado:
        qs = qs.filter(estado=estado)
    lista = list(qs.select_related('asociacion').order_by('-creada_en')[:100])
    nombres: dict[uuid.UUID, str | None] = {}
    if COMISIONISTA in request.roles:
        for cliente_id in {s.asociacion.inversionista_id for s in lista}:
            nombres[cliente_id] = externos.nombre_cliente(cliente_id)
    return JsonResponse({'solicitudes': [solicitud_json(s, nombres.get(s.asociacion.inversionista_id))
                                         for s in lista]})


def _solicitud_visible(request, solicitud_id) -> SolicitudRevision:
    s = SolicitudRevision.objects.select_related('asociacion').filter(
        pk=solicitud_id, asociacion__in=_asociaciones_visibles(request)).first()
    if s is None:
        raise reglas.ReglaAsesoria('NO_ENCONTRADO', 'La orden en revisión no existe.', 404)
    return s


@autenticado(COMISIONISTA, metodos=('POST',))
def firmar_solicitud(request, solicitud_id):
    return JsonResponse(solicitud_json(reglas.firmar_solicitud(_solicitud_visible(request, solicitud_id),
                                                               request.usuario)))


@autenticado(COMISIONISTA, metodos=('POST',))
def rechazar_solicitud(request, solicitud_id):
    motivo = str(request.datos.get('motivo') or '')
    return JsonResponse(solicitud_json(reglas.rechazar_solicitud(_solicitud_visible(request, solicitud_id),
                                                                 request.usuario, motivo)))


@autenticado(INVERSIONISTA, metodos=('POST',))
def cancelar_solicitud(request, solicitud_id):
    return JsonResponse(solicitud_json(reglas.cancelar_solicitud(_solicitud_visible(request, solicitud_id),
                                                                 request.usuario)))


# ---------------------------------------------------------------- perfil de inversión (HU-65)

def _evaluacion_json(p: PerfilInversion) -> dict | None:
    """Factores del modelo ponderado (60 % ingresos, 40 % dependientes); ``None`` en las
    versiones anteriores al 02-dic, cuyo nivel eligió el cliente."""
    if p.ingreso_mensual_usd is None or p.dependientes is None:
        return None
    e = riesgo.evaluar(p.ingreso_mensual_usd, p.dependientes, p.salario_minimo_usd)
    return {
        'salarioMinimoUsd': str(e['salario_minimo_usd']),
        'ingresoEnSalariosMinimos': str(e['salarios_minimos']),
        'factores': {
            'ingresos': {'nivel': riesgo.NOMBRES[e['nivel_ingresos']], 'peso': 60},
            'dependientes': {'nivel': riesgo.NOMBRES[e['nivel_dependientes']], 'peso': 40},
        },
        'puntaje': str(p.puntaje_riesgo if p.puntaje_riesgo is not None else e['puntaje']),
        'nivel': riesgo.NOMBRES[e['nivel']],
    }


def perfil_inversion_json(p: PerfilInversion) -> dict:
    confirmados = ({'por': str(p.dependientes_confirmados_por), 'en': iso(p.dependientes_confirmados_en)}
                   if p.dependientes_confirmados_en else None)
    return {'version': p.version, 'nivelRiesgo': p.nivel_riesgo, 'horizonte': p.horizonte,
            'objetivos': p.objetivos, 'toleranciaPerdida': p.tolerancia_perdida, 'notas': p.notas or None,
            'ingresoMensualUsd': str(p.ingreso_mensual_usd) if p.ingreso_mensual_usd is not None else None,
            'dependientes': p.dependientes, 'dependientesConfirmados': confirmados,
            'evaluacion': _evaluacion_json(p), 'creadoEn': iso(p.creado_en)}


def _perfil_e_historial(inversionista: uuid.UUID) -> dict:
    versiones = list(PerfilInversion.objects.filter(inversionista_id=inversionista).order_by('-version')[:50])
    return {'actual': perfil_inversion_json(versiones[0]) if versiones else None,
            'historial': [perfil_inversion_json(p) for p in versiones],
            'salarioMinimoUsd': str(riesgo.salario_minimo_usd())}


@autenticado(INVERSIONISTA, metodos=('GET', 'PUT'))
def perfil_inversion(request):
    """El perfil vigente y su historial; PUT guarda una versión nueva con el nivel calculado."""
    if request.method == 'PUT':
        reglas.guardar_perfil_inversion(request.usuario, request.datos)
    return JsonResponse(_perfil_e_historial(request.usuario))


@autenticado(COMISIONISTA)
def perfil_inversion_cliente(request, cliente_id):
    """El comisionista consulta el perfil de un cliente vigente (para definir su estrategia)."""
    a = _cliente(request, cliente_id)
    return JsonResponse(_perfil_e_historial(a.inversionista_id))


@autenticado(COMISIONISTA, metodos=('POST',))
def confirmar_dependientes(request, cliente_id):
    """El comisionista vigente confirma los dependientes económicos de su cliente."""
    a = _cliente(request, cliente_id)
    reglas.confirmar_dependientes(a, request.usuario)
    return JsonResponse(_perfil_e_historial(a.inversionista_id))


# ---------------------------------------------------------------- comisiones del comisionista (HU-56)

def _fecha(valor: str | None, campo: str) -> date | None:
    if not valor:
        return None
    try:
        return date.fromisoformat(valor)
    except ValueError as exc:
        raise reglas.ReglaAsesoria('DATOS_INVALIDOS', f'{campo} inválida', 400,
                                   {campo: 'fecha AAAA-MM-DD'}) from exc


def _comisiones_por_orden(ids: list[uuid.UUID]) -> dict[str, dict]:
    """ms06 en lotes de 100 (la lista de ids va en la URL)."""
    resultado: dict[str, dict] = {}
    for inicio in range(0, len(ids), 100):
        resultado.update(externos.comisiones_ordenes(ids[inicio:inicio + 100]))
    return resultado


def _acumular(acumulado: dict, comision: dict | None) -> None:
    acumulado['ordenes'] += 1
    if comision:
        acumulado['cobradas'] += 1
        acumulado['comisionTotal'] += Decimal(comision['total'])
        acumulado['parteComisionista'] += Decimal(comision['parteComisionista'])
        acumulado['liquidado'] += Decimal(comision['parteLiquidada'])


def _resumen(a: dict) -> dict:
    return {'ordenes': int(a['ordenes']), 'cobradas': int(a['cobradas']),
            'comisionTotal': _dinero(a['comisionTotal']), 'parteComisionista': _dinero(a['parteComisionista'])}


def _ordenes_en_rango(comisionista: uuid.UUID, desde: date | None, hasta: date | None) -> list[OrdenFirmada]:
    qs = OrdenFirmada.objects.filter(asociacion__comisionista_id=comisionista).select_related('asociacion')
    zona = timezone.get_current_timezone()
    if desde:
        qs = qs.filter(firmada_en__gte=datetime.combine(desde, time.min, tzinfo=zona))
    if hasta:
        qs = qs.filter(firmada_en__lte=datetime.combine(hasta, time.max, tzinfo=zona))
    return list(qs.order_by('-firmada_en')[:settings.COMISIONES_MAXIMO_ORDENES])


@autenticado(COMISIONISTA)
def comisiones_comisionista(request):
    """Comisiones del comisionista por orden, cliente y mes (UI-COM-06). ``?desde=&hasta=``.

    La parte del comisionista sale del reparto que ms06 cobró en cada orden ejecutada. Lo que
    un administrador ya le pagó (HU-66) cuenta como *liquidado*; el resto, *por liquidar*.
    """
    desde, hasta = _fecha(request.GET.get('desde'), 'desde'), _fecha(request.GET.get('hasta'), 'hasta')
    if desde and hasta and desde > hasta:
        return error(400, 'DATOS_INVALIDOS', 'desde es posterior a hasta')
    lista = _ordenes_en_rango(request.usuario, desde, hasta)
    cobradas = _comisiones_por_orden([o.orden_id for o in lista])
    nombres = {c: externos.nombre_cliente(c) for c in {o.asociacion.inversionista_id for o in lista}}
    filas: list[dict] = []
    por_cliente: dict = defaultdict(lambda: defaultdict(Decimal))
    por_mes: dict = defaultdict(lambda: defaultdict(Decimal))
    total: dict = defaultdict(Decimal)
    zona = timezone.get_current_timezone()
    for o in lista:
        comision = _comision_json(cobradas.get(str(o.orden_id)))
        cliente_id = o.asociacion.inversionista_id
        filas.append({'ordenId': str(o.orden_id), 'clienteId': str(cliente_id), 'clienteNombre': nombres[cliente_id],
                      'ticker': o.ticker, 'lado': o.lado, 'cantidad': int(o.cantidad), 'origen': o.origen,
                      'firmadaEn': iso(o.firmada_en), 'comision': comision,
                      'liquidacion': estado_liquidacion(comision)})
        for acumulado in (por_cliente[cliente_id], por_mes[o.firmada_en.astimezone(zona).strftime('%Y-%m')], total):
            _acumular(acumulado, comision)
    return JsonResponse({
        'desde': desde.isoformat() if desde else None, 'hasta': hasta.isoformat() if hasta else None,
        'truncado': len(lista) == settings.COMISIONES_MAXIMO_ORDENES,
        'total': {**_resumen(total), 'porLiquidar': _dinero(total['parteComisionista'] - total['liquidado']),
                  'liquidado': _dinero(total['liquidado'])},
        'porCliente': sorted(({'clienteId': str(c), 'clienteNombre': nombres[c], **_resumen(a)}
                              for c, a in por_cliente.items()), key=lambda f: f['clienteNombre'] or ''),
        'porMes': [{'periodo': m, **_resumen(a)} for m, a in sorted(por_mes.items(), reverse=True)],
        'ordenes': filas,
    })


# ---------------------------------------------------------------- chat

def _chat(request, a: Asociacion, rol: str) -> JsonResponse:
    if request.method == 'POST':
        texto = str(request.datos.get('texto') or '').strip()
        if not 1 <= len(texto) <= settings.MENSAJE_LARGO_MAXIMO:
            return error(400, 'DATOS_INVALIDOS', 'Mensaje inválido',
                         errores={'texto': f'de 1 a {settings.MENSAJE_LARGO_MAXIMO} caracteres'})
        m = Mensaje.objects.create(asociacion=a, autor_id=request.usuario, autor_rol=rol, texto=texto)
        cuerpo = mensaje_json(m)
        # En vivo por db04 → ms13 una vez guardado (si la transacción se revierte, no sale).
        transaction.on_commit(lambda: tiempo_real.publicar_mensaje(a, cuerpo))
        return JsonResponse(cuerpo, status=201)
    desde = request.GET.get('desde')
    qs = a.mensajes.order_by('-id')
    if desde and desde.isdigit():
        qs = qs.filter(id__gt=int(desde))
    mensajes = list(qs[:LIMITE_MENSAJES])[::-1]
    a.mensajes.filter(leido_en__isnull=True).exclude(autor_id=request.usuario).update(leido_en=timezone.now())
    return JsonResponse({'asociacionId': str(a.id), 'mensajes': [mensaje_json(m) for m in mensajes]})


@autenticado(INVERSIONISTA, metodos=('GET', 'POST'))
def chat_inversionista(request):
    a = reglas.vigente_de_inversionista(request.usuario)
    if a is None:
        return error(404, 'SIN_ASOCIACION', 'No tiene comisionista.')
    return _chat(request, a, Mensaje.Rol.INVERSIONISTA)


@autenticado(COMISIONISTA, metodos=('GET', 'POST'))
def chat_comisionista(request, cliente_id):
    return _chat(request, _cliente(request, cliente_id), Mensaje.Rol.COMISIONISTA)


# ---------------------------------------------------------------- interno

def asociacion_vigente_interna(request):
    """``GET /interno/asociaciones/vigente?comisionistaId=&clienteId=`` (ms01, AUD-232)."""
    comisionista = _uuid(request.GET.get('comisionistaId'))
    cliente_id = _uuid(request.GET.get('clienteId'))
    if comisionista is None or cliente_id is None:
        return error(400, 'DATOS_INVALIDOS', 'comisionistaId y clienteId son UUID obligatorios')
    return JsonResponse({'vigente': reglas.vigente_con_cliente(comisionista, cliente_id) is not None})
