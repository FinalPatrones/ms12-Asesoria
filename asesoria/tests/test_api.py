import json
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from asesoria.models import Asociacion, Bitacora, EventoOutbox, Mensaje, OrdenFirmada, PerfilComisionista, Plan
from asesoria.servicios import externos

INV = uuid.UUID('11111111-1111-4111-8111-111111111111')
OTRO_INV = uuid.UUID('22222222-2222-4222-8222-222222222222')
COM = uuid.UUID('33333333-3333-4333-8333-333333333333')
OTRO_COM = uuid.UUID('44444444-4444-4444-8444-444444444444')


def ficha(cid, nombre='Carlos'):
    return {'id': str(cid), 'nombre': nombre, 'apellido': 'Ruiz', 'estado': 'ACTIVO',
            'certificacion': {'numero': 'AMV-1', 'entidad': 'AMV', 'vigenteHasta': '2030-01-01'},
            'desde': '2026-10-01T00:00:00Z',
            'avatar': {'tipo': 'FOTO', 'color': '#1F6FEB', 'url': f'/api/usuarios/{cid}/avatar?v=f1'}}


def vista(ticker='AAPL', total='1020.00', suficiente=True):
    return {'ticker': ticker, 'mercadoCodigo': 'NASDAQ', 'totalEstimado': total, 'suficiente': suficiente,
            'disponible': '5000.00'}


class Base(TestCase):
    def setUp(self):
        self.ms01 = mock.patch.object(externos, 'comisionista', side_effect=lambda cid: ficha(cid)).start()
        mock.patch.object(externos, 'comisionistas', return_value=[ficha(COM), ficha(OTRO_COM, 'Diana')]).start()
        self.ms04 = mock.patch.object(externos, 'previsualizar', return_value=vista()).start()
        self.estado = mock.patch.object(externos, 'estado_ordenes', return_value={}).start()
        self.comisiones = mock.patch.object(externos, 'comisiones_ordenes', return_value={}).start()
        mock.patch.object(externos, 'nombre_cliente', return_value='Ana Pérez').start()
        mock.patch.object(externos, 'avatar', return_value={'tipo': 'PREDETERMINADO', 'color': '#2DA44E',
                                                            'url': '/api/usuarios/x/avatar?v=p1'}).start()
        self.addCleanup(mock.patch.stopall)

    def pedir(self, metodo, ruta, usuario=None, roles='', cuerpo=None, **params):
        cabeceras = {}
        if usuario:
            cabeceras = {'HTTP_X_USUARIO_ID': str(usuario), 'HTTP_X_USUARIO_ROLES': roles}
        llamada = getattr(self.client, metodo.lower())
        if metodo == 'GET':
            return llamada(ruta, params, **cabeceras)
        return llamada(ruta, json.dumps(cuerpo) if cuerpo is not None else '', content_type='application/json',
                       **cabeceras)

    def inv(self, metodo, ruta, cuerpo=None, usuario=INV, **params):
        return self.pedir(metodo, ruta, usuario, 'INVERSIONISTA', cuerpo, **params)

    def com(self, metodo, ruta, cuerpo=None, usuario=COM, **params):
        return self.pedir(metodo, ruta, usuario, 'COMISIONISTA', cuerpo, **params)

    def asociar(self, inversionista=INV, monto='2000'):
        r = self.inv('POST', '/asesoria/asociaciones', {'comisionistaId': str(COM), 'montoAutorizado': monto,
                                                         'aceptaTerminos': True}, usuario=inversionista)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def eventos(self, tipo):
        return [e.payload for e in EventoOutbox.objects.filter(tipo=tipo).order_by('creado_en')]


class AutenticacionTests(Base):
    def test_sin_sesion_rol_equivocado_metodo_y_json(self):
        self.assertEqual(self.pedir('GET', '/comisionistas').status_code, 401)
        self.assertEqual(self.com('GET', '/asesoria/asociacion').status_code, 403)
        self.assertEqual(self.inv('GET', '/asesoria/clientes').status_code, 403)
        self.assertEqual(self.inv('PUT', '/asesoria/asociaciones', {}).status_code, 405)
        r = self.client.post('/asesoria/asociaciones', 'no json', content_type='application/json',
                             HTTP_X_USUARIO_ID=str(INV), HTTP_X_USUARIO_ROLES='INVERSIONISTA')
        self.assertEqual(r.json()['error'], 'JSON_INVALIDO')

    def test_ms01_caido_da_503(self):
        externos.comisionistas.side_effect = externos.ServicioNoDisponible('ms01 caído')
        self.assertEqual(self.inv('GET', '/comisionistas').status_code, 503)


class CatalogoTests(Base):
    def test_catalogo_con_perfil_y_estadisticas(self):
        PerfilComisionista.objects.create(usuario_id=COM, titular='Tecnología USA', experiencia_anios=8,
                                          especialidades=['Tecnología'])
        self.asociar()
        r = self.inv('GET', '/comisionistas', usuario=OTRO_INV)
        carlos, diana = r.json()['comisionistas']
        self.assertEqual(carlos['perfil']['titular'], 'Tecnología USA')
        self.assertEqual(carlos['estadisticas']['clientesVigentes'], 1)
        self.assertEqual(diana['perfil']['estilo'], 'MODERADO')
        self.assertEqual(self.inv('GET', f'/comisionistas/{COM}').json()['certificacion']['entidad'], 'AMV')
        self.assertEqual(self.inv('GET', f'/comisionistas/{COM}').json()['avatar']['tipo'], 'FOTO')
        self.ms01.side_effect = lambda cid: None
        self.assertEqual(self.inv('GET', f'/comisionistas/{uuid.uuid4()}').status_code, 404)

    def test_el_comisionista_edita_su_perfil_publico(self):
        self.assertEqual(self.com('GET', '/comisionistas/me/perfil').json()['aceptaClientes'], True)
        r = self.com('PUT', '/comisionistas/me/perfil', {
            'titular': 'Dividendos', 'biografia': 'CFA nivel II', 'experienciaAnios': 5, 'estilo': 'CONSERVADOR',
            'especialidades': ['Energía'], 'mercados': ['NYSE'], 'idiomas': ['Español'], 'aceptaClientes': False})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(PerfilComisionista.objects.get(pk=COM).estilo, 'CONSERVADOR')
        r = self.com('PUT', '/comisionistas/me/perfil', {'experienciaAnios': 99, 'estilo': 'X',
                                                         'especialidades': 'no', 'aceptaClientes': 'si',
                                                         'titular': 'x' * 200, 'biografia': 'y' * 2100})
        self.assertEqual(set(r.json()['errores']),
                         {'experienciaAnios', 'estilo', 'especialidades', 'aceptaClientes', 'titular', 'biografia'})
        self.assertEqual(self.inv('PUT', '/comisionistas/me/perfil', {}).status_code, 403)


class AsociacionTests(Base):
    def test_elige_una_sola_vez_y_ve_a_su_comisionista(self):
        datos = self.asociar()
        self.assertEqual(datos['montoDisponible'], '2000.00')
        r = self.inv('POST', '/asesoria/asociaciones', {'comisionistaId': str(OTRO_COM), 'montoAutorizado': 10,
                                                         'aceptaTerminos': True})
        self.assertEqual(r.json()['error'], 'YA_TIENE_COMISIONISTA')
        actual = self.inv('GET', '/asesoria/asociacion').json()
        self.assertEqual(actual['comisionista']['nombre'], 'Carlos')
        self.assertEqual(actual['mensajesNoLeidos'], 0)
        self.assertEqual(self.eventos('AsociacionCreada')[0]['montoAutorizado'], '2000.00')

    def test_valida_lo_que_envia_el_inversionista(self):
        r = self.inv('POST', '/asesoria/asociaciones', {'comisionistaId': 'x'})
        self.assertEqual(set(r.json()['errores']), {'comisionistaId', 'aceptaTerminos', 'montoAutorizado'})
        r = self.inv('POST', '/asesoria/asociaciones', {'comisionistaId': str(COM), 'montoAutorizado': -5,
                                                         'aceptaTerminos': True})
        self.assertEqual(r.status_code, 400)
        r = self.inv('POST', '/asesoria/asociaciones', {'comisionistaId': str(INV), 'montoAutorizado': 5,
                                                         'aceptaTerminos': True})
        self.assertEqual(r.status_code, 400)
        self.ms01.side_effect = lambda cid: None
        r = self.inv('POST', '/asesoria/asociaciones', {'comisionistaId': str(COM), 'montoAutorizado': 5,
                                                         'aceptaTerminos': True})
        self.assertEqual(r.json()['error'], 'COMISIONISTA_NO_DISPONIBLE')

    def test_no_elige_a_quien_no_recibe_clientes(self):
        PerfilComisionista.objects.create(usuario_id=COM, acepta_clientes=False)
        r = self.inv('POST', '/asesoria/asociaciones', {'comisionistaId': str(COM), 'montoAutorizado': 5,
                                                         'aceptaTerminos': True})
        self.assertEqual(r.json()['error'], 'NO_ACEPTA_CLIENTES')

    def test_cambia_el_monto_y_termina_cancelando_los_planes(self):
        self.asociar()
        self.assertEqual(self.inv('PATCH', '/asesoria/asociacion', {'montoAutorizado': '500.5'}).json()
                         ['montoAutorizado'], '500.50')
        self.assertEqual(self.inv('PATCH', '/asesoria/asociacion', {}).status_code, 400)
        self.ms04.return_value = vista(total='900.00')
        self.com('POST', f'/asesoria/clientes/{INV}/ordenes', {'ticker': 'aapl', 'lado': 'COMPRA', 'cantidad': 4})
        r = self.inv('DELETE', '/asesoria/asociacion', {'motivo': 'Cambio de estrategia'})
        self.assertEqual(r.json()['estado'], 'TERMINADA')
        self.assertEqual(Plan.objects.get().estado, Plan.Estado.CANCELADO)
        self.assertEqual(self.inv('GET', '/asesoria/asociacion').status_code, 404)
        self.assertEqual(self.com('GET', f'/asesoria/clientes/{INV}').status_code, 404)
        acciones = list(Bitacora.objects.order_by('id').values_list('accion', flat=True))
        self.assertEqual(acciones, ['ASOCIACION_CREADA', 'MONTO_CAMBIADO', 'PLAN_CREADO', 'ASOCIACION_TERMINADA'])
        self.asociar(monto='10')  # puede volver a elegir


class OperacionTests(Base):
    def setUp(self):
        super().setUp()
        self.asociar()

    def test_dentro_del_monto_firma_y_descuenta(self):
        r = self.com('POST', f'/asesoria/clientes/{INV}/ordenes', {'ticker': 'aapl', 'lado': 'COMPRA',
                                                                   'tipo': 'LIMIT', 'cantidad': 5,
                                                                   'precioLimite': '200.00'})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()['resultado'], 'FIRMADA')
        self.assertEqual(r.json()['asociacion']['montoDisponible'], '980.00')
        evento = self.eventos('OrdenFirmada')[0]
        self.assertEqual((evento['usuarioId'], evento['comisionistaId'], evento['origen'], evento['precioLimite']),
                         (str(INV), str(COM), 'MANDATO', '200.00'))
        self.assertEqual(evento['ordenId'], r.json()['orden']['ordenId'])
        self.ms04.assert_called_with(INV, {'ticker': 'AAPL', 'lado': 'COMPRA', 'tipo': 'LIMIT', 'cantidad': 5,
                                           'confirmarEncolado': True, 'precioLimite': '200.00'})

    def test_si_excede_el_monto_queda_un_plan_y_las_ventas_no_consumen_monto(self):
        self.ms04.return_value = vista(total='2500.00')
        r = self.com('POST', f'/asesoria/clientes/{INV}/ordenes', {'ticker': 'MSFT', 'lado': 'COMPRA', 'cantidad': 6,
                                                                   'justificacion': 'Resultados trimestrales'})
        self.assertEqual(r.json()['resultado'], 'PLAN')
        self.assertEqual(r.json()['plan']['justificacion'], 'Resultados trimestrales')
        self.assertEqual(OrdenFirmada.objects.count(), 0)
        r = self.com('POST', f'/asesoria/clientes/{INV}/ordenes', {'ticker': 'MSFT', 'lado': 'VENTA', 'cantidad': 6})
        self.assertEqual(r.json()['resultado'], 'FIRMADA')
        self.assertEqual(Asociacion.objects.get().monto_usado, Decimal('0'))

    def test_errores_de_la_orden_y_del_cliente(self):
        r = self.com('POST', f'/asesoria/clientes/{INV}/ordenes', {'ticker': '', 'lado': 'X', 'tipo': 'Y',
                                                                   'cantidad': 1.5})
        self.assertEqual(set(r.json()['errores']), {'ticker', 'lado', 'tipo', 'cantidad'})
        self.ms04.return_value = vista(suficiente=False)
        self.assertEqual(self.com('POST', f'/asesoria/clientes/{INV}/ordenes',
                                  {'ticker': 'AAPL', 'lado': 'COMPRA', 'cantidad': 1}).json()['error'],
                         'FONDOS_INSUFICIENTES')
        self.ms04.side_effect = externos.OrdenInvalida('Acción deshabilitada', {'ticker': 'no'})
        r = self.com('POST', f'/asesoria/clientes/{INV}/ordenes', {'ticker': 'ZZZ', 'lado': 'COMPRA', 'cantidad': 1})
        self.assertEqual((r.status_code, r.json()['error']), (422, 'ORDEN_INVALIDA'))
        # Otro comisionista no opera para este cliente (autorización por objeto).
        r = self.com('POST', f'/asesoria/clientes/{INV}/ordenes', {'ticker': 'AAPL', 'lado': 'COMPRA',
                                                                   'cantidad': 1}, usuario=OTRO_COM)
        self.assertEqual(r.status_code, 404)

    def test_cartera_del_comisionista(self):
        self.asociar(inversionista=OTRO_INV)
        clientes = self.com('GET', '/asesoria/clientes').json()['clientes']
        self.assertEqual({c['inversionistaId'] for c in clientes}, {str(INV), str(OTRO_INV)})
        self.assertEqual(self.com('GET', '/asesoria/clientes', usuario=OTRO_COM).json()['clientes'], [])
        self.assertEqual(self.com('GET', f'/asesoria/clientes/{INV}').json()['montoAutorizado'], '2000.00')
        self.assertEqual(clientes[0]['clienteNombre'], 'Ana Pérez')
        self.assertEqual(clientes[0]['clienteAvatar']['tipo'], 'PREDETERMINADO')


class PlanTests(Base):
    def setUp(self):
        super().setUp()
        self.asociar(monto='100')
        self.ms04.side_effect = [vista('AAPL', '600.00'), vista('XOM', '400.00')]
        r = self.com('POST', f'/asesoria/clientes/{INV}/planes', {
            'titulo': 'Tecnología y energía', 'justificacion': 'Diversificar',
            'items': [{'ticker': 'AAPL', 'lado': 'COMPRA', 'cantidad': 50}, {'ticker': 'XOM', 'lado': 'COMPRA',
                                                                           'cantidad': 30}]})
        self.assertEqual(r.status_code, 201, r.content)
        self.plan = r.json()

    def test_el_cliente_aprueba_con_un_clic_y_se_firman_las_ordenes(self):
        self.assertEqual(self.plan['totalEstimado'], '1000.00')
        pendientes = self.inv('GET', '/asesoria/planes', estado='PENDIENTE').json()['planes']
        self.assertEqual(len(pendientes), 1)
        r = self.inv('POST', f"/asesoria/planes/{self.plan['id']}/aprobar")
        self.assertEqual(r.json()['estado'], 'APROBADO')
        firmadas = self.eventos('OrdenFirmada')
        self.assertEqual([(e['ticker'], e['origen']) for e in firmadas], [('AAPL', 'PLAN'), ('XOM', 'PLAN')])
        self.assertEqual({e['ordenId'] for e in firmadas}, {i['ordenId'] for i in r.json()['items']})
        self.assertEqual(Asociacion.objects.get().monto_usado, Decimal('0'))
        self.assertEqual(self.inv('POST', f"/asesoria/planes/{self.plan['id']}/rechazar").json()['error'],
                         'PLAN_RESPONDIDO')
        self.assertEqual(len(self.eventos('PlanAprobado')), 1)

    def test_rechazo_retiro_vencimiento_y_aislamiento(self):
        self.assertEqual(self.inv('POST', f"/asesoria/planes/{self.plan['id']}/aprobar", usuario=OTRO_INV)
                         .status_code, 404)
        r = self.inv('POST', f"/asesoria/planes/{self.plan['id']}/rechazar", {'motivo': 'Muy arriesgado'})
        self.assertEqual((r.json()['estado'], r.json()['motivoRechazo']), ('RECHAZADO', 'Muy arriesgado'))
        self.ms04.side_effect = None
        self.ms04.return_value = vista(total='900')
        otro = self.com('POST', f'/asesoria/clientes/{INV}/ordenes', {'ticker': 'AAPL', 'lado': 'COMPRA',
                                                                      'cantidad': 4}).json()['plan']
        self.assertEqual(self.com('POST', f"/asesoria/planes/{otro['id']}/retirar").json()['estado'], 'CANCELADO')
        vencido = self.com('POST', f'/asesoria/clientes/{INV}/ordenes', {'ticker': 'AAPL', 'lado': 'COMPRA',
                                                                         'cantidad': 4}).json()['plan']
        Plan.objects.filter(pk=vencido['id']).update(vence_en=timezone.now() - timedelta(minutes=1))
        r = self.inv('POST', f"/asesoria/planes/{vencido['id']}/aprobar")
        self.assertEqual(r.json()['error'], 'PLAN_RESPONDIDO')
        self.assertEqual(Plan.objects.get(pk=vencido['id']).estado, Plan.Estado.EXPIRADO)
        estados = {p['estado'] for p in self.com('GET', '/asesoria/planes', cliente=str(INV)).json()['planes']}
        self.assertEqual(estados, {'RECHAZADO', 'CANCELADO', 'EXPIRADO'})

    def test_valida_el_plan(self):
        r = self.com('POST', f'/asesoria/clientes/{INV}/planes', {'titulo': 'x', 'items': []})
        self.assertEqual(set(r.json()['errores']), {'titulo', 'items'})
        r = self.com('POST', f'/asesoria/clientes/{INV}/planes', {'titulo': 'Plan', 'items': ['x']})
        self.assertEqual(r.json()['errores'], {'items[0]': 'debe ser un objeto'})


class OrdenesChatBitacoraTests(Base):
    def setUp(self):
        super().setUp()
        self.asociar()

    def test_ordenes_con_el_estado_de_ms04(self):
        orden = self.com('POST', f'/asesoria/clientes/{INV}/ordenes', {'ticker': 'AAPL', 'lado': 'COMPRA',
                                                                       'cantidad': 2}).json()['orden']
        self.estado.return_value = {orden['ordenId']: {'estado': 'EJECUTADA', 'motivo': None,
                                                       'cantidadEjecutada': 2, 'precioPromedio': 200}}
        self.comisiones.return_value = {orden['ordenId']: {
            'ordenId': orden['ordenId'], 'base': 400, 'porcentaje': 2, 'total': 8, 'parteAccionesUd': 4.8,
            'parteComisionista': 3.2}}
        lista = self.inv('GET', '/asesoria/ordenes').json()['ordenes']
        self.assertEqual((lista[0]['estado'], lista[0]['origen']), ('EJECUTADA', 'MANDATO'))
        self.assertEqual(lista[0]['comision'], {'base': '400.00', 'porcentaje': '2.00', 'total': '8.00',
                                                'parteAccionesUd': '4.80', 'parteComisionista': '3.20',
                                            'parteLiquidada': '0.00', 'liquidacionId': None})
        self.comisiones.return_value = {}
        self.estado.side_effect = externos.ServicioNoDisponible('ms04')
        sin_ms04 = self.com('GET', '/asesoria/ordenes').json()['ordenes'][0]
        self.assertIsNone(sin_ms04['estado'])
        self.assertIsNone(sin_ms04['comision'])
        bitacora = self.inv('GET', '/asesoria/bitacora').json()['bitacora']
        self.assertEqual(bitacora[0]['accion'], 'ORDEN_FIRMADA')

    def test_chat_entre_los_dos_con_no_leidos(self):
        r = self.inv('POST', '/asesoria/chat', {'texto': '¿Qué opina de NVDA?'})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.com('GET', '/asesoria/clientes').json()['clientes'][0]['mensajesNoLeidos'], 1)
        respuesta = self.com('POST', f'/asesoria/clientes/{INV}/chat', {'texto': 'Esperaría al reporte.'}).json()
        conversacion = self.com('GET', f'/asesoria/clientes/{INV}/chat').json()['mensajes']
        self.assertEqual([m['autorRol'] for m in conversacion], ['INVERSIONISTA', 'COMISIONISTA'])
        self.assertEqual(self.com('GET', '/asesoria/clientes').json()['clientes'][0]['mensajesNoLeidos'], 0)
        nuevos = self.inv('GET', '/asesoria/chat', desde=str(r.json()['id'])).json()['mensajes']
        self.assertEqual([m['id'] for m in nuevos], [respuesta['id']])
        self.assertIsNotNone(Mensaje.objects.get(pk=respuesta['id']).leido_en)
        self.assertEqual(self.inv('POST', '/asesoria/chat', {'texto': ' '}).status_code, 400)
        self.assertEqual(self.com('GET', f'/asesoria/clientes/{INV}/chat', usuario=OTRO_COM).status_code, 404)
        self.assertEqual(self.inv('GET', '/asesoria/chat', usuario=OTRO_INV).status_code, 404)


    def test_chat_se_entrega_en_vivo_despues_de_guardar(self):
        with mock.patch('asesoria.servicios.tiempo_real.publicar_mensaje') as publicar:
            with self.captureOnCommitCallbacks(execute=True):
                r = self.inv('POST', '/asesoria/chat', {'texto': 'Hola'})
        self.assertEqual(r.status_code, 201)
        asociacion, cuerpo = publicar.call_args.args
        self.assertEqual(asociacion.inversionista_id, INV)
        self.assertEqual(cuerpo['id'], r.json()['id'])

class InternoYDocsTests(Base):
    def test_asociacion_vigente_para_ms01(self):
        self.asociar()
        r = self.client.get('/interno/asociaciones/vigente', {'comisionistaId': str(COM), 'clienteId': str(INV)})
        self.assertEqual(r.json(), {'vigente': True})
        r = self.client.get('/interno/asociaciones/vigente', {'comisionistaId': str(OTRO_COM),
                                                             'clienteId': str(INV)})
        self.assertEqual(r.json(), {'vigente': False})
        self.assertEqual(self.client.get('/interno/asociaciones/vigente').status_code, 400)

    def test_salud_y_documentacion(self):
        self.assertEqual(self.client.get('/salud').json()['servicio'], 'ms12')
        especificacion = self.client.get('/docs/openapi.json').json()
        self.assertIn('/asesoria/clientes/{clienteId}/ordenes', especificacion['paths'])
        self.assertIn(b'swagger-ui', self.client.get('/docs/').content)
