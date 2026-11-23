import json
import uuid
from decimal import Decimal
from unittest import mock

import httpx
from django.test import TestCase, override_settings

from asesoria.estados import Aprobado, Cancelado, Expirado, Pendiente, Rechazado, TransicionInvalida, estado_de
from asesoria.models import Asociacion, EventoOutbox, Plan
from asesoria.servicios import externos, publicador, tiempo_real
from asesoria.servicios.sobre import crear_sobre


def transporte(manejador):
    original = httpx.Client

    def cliente(**kwargs):
        return original(transport=httpx.MockTransport(manejador), **kwargs)
    return mock.patch.object(externos.httpx, 'Client', side_effect=cliente)


@override_settings(MS01_URL='http://ms01', MS04_URL='http://ms04', MS06_URL='http://ms06')
class ExternosTests(TestCase):
    def test_ms01_y_ms04(self):
        cid = uuid.uuid4()

        def responder(peticion: httpx.Request):
            ruta = peticion.url.path
            if ruta == '/interno/comisionistas':
                return httpx.Response(200, json=[{'id': str(cid)}])
            if ruta == f'/interno/comisionistas/{cid}':
                return httpx.Response(200, json={'id': str(cid)})
            if ruta.startswith('/interno/comisionistas/'):
                return httpx.Response(404, json={})
            if ruta.endswith('/contacto'):
                return httpx.Response(200, json={'nombre': 'Ana', 'correo': 'a@x.co'})
            if ruta == f'/interno/usuarios/{cid}/avatar':
                return httpx.Response(200, json={'tipo': 'FOTO', 'color': '#1F6FEB', 'url': '/api/x'})
            if ruta.endswith('/avatar'):
                return httpx.Response(404, json={})
            if ruta == '/interno/ordenes/previsualizar':
                return httpx.Response(200, json={'suficiente': True})
            if ruta == '/interno/ordenes':
                return httpx.Response(200, json=[{'usuarioId': 'u', 'orden': {'id': 'o1', 'estado': 'ENVIADA'}}])
            if ruta == '/interno/comisiones/ordenes':
                return httpx.Response(200, json=[{'ordenId': 'o1', 'base': 1000, 'porcentaje': 2, 'total': 20,
                                                  'parteAccionesUd': 12, 'parteComisionista': 8}])
            return httpx.Response(500)

        with transporte(responder):
            self.assertEqual(externos.comisionistas()[0]['id'], str(cid))
            self.assertEqual(externos.comisionista(cid)['id'], str(cid))
            self.assertIsNone(externos.comisionista(uuid.uuid4()))
            self.assertTrue(externos.previsualizar(cid, {'ticker': 'AAPL'})['suficiente'])
            self.assertEqual(externos.estado_ordenes([uuid.uuid4()])['o1']['estado'], 'ENVIADA')
            self.assertEqual(externos.estado_ordenes([]), {})
            self.assertEqual(externos.comisiones_ordenes([uuid.uuid4()])['o1']['parteComisionista'], 8)
            self.assertEqual(externos.comisiones_ordenes([]), {})
            self.assertEqual(externos.nombre_cliente(cid), 'Ana')
            self.assertEqual(externos.avatar(cid)['tipo'], 'FOTO')
            self.assertIsNone(externos.avatar(uuid.uuid4()))

    def test_errores(self):
        def responder(peticion: httpx.Request):
            if peticion.url.path == '/interno/ordenes/previsualizar':
                return httpx.Response(422, json={'detail': 'Acción deshabilitada', 'errores': {'ticker': 'x'}})
            if peticion.url.path == '/interno/ordenes':
                return httpx.Response(400, text='mal')
            return httpx.Response(503)

        with transporte(responder):
            with self.assertRaises(externos.OrdenInvalida) as error:
                externos.previsualizar(uuid.uuid4(), {})
            self.assertEqual(error.exception.campos, {'ticker': 'x'})
            self.assertEqual(externos.estado_ordenes([uuid.uuid4()]), {})
            self.assertEqual(externos.comisiones_ordenes([uuid.uuid4()]), {})
            with self.assertRaises(externos.ServicioNoDisponible):
                externos.comisionistas()
            self.assertIsNone(externos.nombre_cliente(uuid.uuid4()))
            self.assertIsNone(externos.avatar(uuid.uuid4()))

        def caido(_peticion):
            raise httpx.ConnectError('sin red')

        with transporte(caido):
            self.assertEqual(externos.comisiones_ordenes([uuid.uuid4()]), {})
        with transporte(caido), self.assertRaises(externos.ServicioNoDisponible):
            externos.comisionistas()


class PublicadorTests(TestCase):
    def test_publica_y_marca_y_para_en_el_primer_error(self):
        for tipo in ('OrdenFirmada', 'PlanCreado'):
            sobre = crear_sobre(tipo, __import__('django.utils.timezone').utils.timezone.now(), {'x': 1})
            EventoOutbox.objects.create(event_id=sobre['eventId'], tipo=tipo, payload=sobre)
        canal = mock.Mock()
        canal.basic_publish.side_effect = [None, RuntimeError('nack')]
        with self.assertRaises(RuntimeError):
            publicador.publicar_pendientes(canal, 10)
        self.assertEqual(EventoOutbox.objects.filter(publicado_en__isnull=False).count(), 1)
        canal.basic_publish.side_effect = None
        self.assertEqual(publicador.publicar_pendientes(canal, 10), 1)
        primera = canal.basic_publish.call_args_list[0].kwargs
        self.assertEqual(primera['routing_key'], 'OrdenFirmada')


class TiempoRealTests(TestCase):
    """Chat en vivo por db04 (usuario.{id}) para ms13."""

    def setUp(self):
        self.asociacion = Asociacion(id=uuid.uuid4(), inversionista_id=uuid.uuid4(),
                                     comisionista_id=uuid.uuid4(), monto_autorizado=Decimal('100'))
        self.mensaje = {'id': 7, 'autorId': str(self.asociacion.inversionista_id), 'texto': 'Hola'}
        tiempo_real._cliente_para.cache_clear()  # pylint: disable=protected-access
        self.addCleanup(tiempo_real._cliente_para.cache_clear)  # pylint: disable=protected-access

    def test_sin_redis_configurado_no_publica(self):
        with self.settings(REDIS_CACHE_URL=''):
            self.assertEqual(tiempo_real.publicar_mensaje(self.asociacion, self.mensaje), 0)

    def test_publica_a_las_dos_partes(self):
        cliente = mock.Mock()
        with self.settings(REDIS_CACHE_URL='redis://db04:6379/0'), \
                mock.patch('redis.Redis.from_url', return_value=cliente) as crear:
            self.assertEqual(tiempo_real.publicar_mensaje(self.asociacion, self.mensaje), 2)
            tiempo_real.publicar_mensaje(self.asociacion, self.mensaje)
        crear.assert_called_once()
        canales = [c.args[0] for c in cliente.publish.call_args_list[:2]]
        self.assertEqual(canales, [f'usuario.{self.asociacion.inversionista_id}',
                                   f'usuario.{self.asociacion.comisionista_id}'])
        sobre = json.loads(cliente.publish.call_args_list[0].args[1])
        self.assertEqual(sobre['tipo'], 'chat.mensaje')
        self.assertEqual(sobre['datos']['texto'], 'Hola')
        self.assertEqual(sobre['datos']['comisionistaId'], str(self.asociacion.comisionista_id))

    def test_un_fallo_de_redis_no_rompe_el_envio(self):
        cliente = mock.Mock()
        cliente.publish.side_effect = [ConnectionError('db04 caída'), 1]
        with self.settings(REDIS_CACHE_URL='redis://db04:6379/0'), \
                mock.patch('redis.Redis.from_url', return_value=cliente), \
                self.assertLogs('asesoria.servicios.tiempo_real', 'WARNING'):
            self.assertEqual(tiempo_real.publicar_mensaje(self.asociacion, self.mensaje), 1)


class EstadoPlanTests(TestCase):
    """Patrón State del ciclo de vida de la propuesta (``asesoria.estados``).

    Prueba la máquina de estados aislada del ORM y de la mensajería: un ``Plan`` sin guardar
    basta como Context, porque el estado solo lee/escribe el atributo ``estado``.
    """

    def plan(self, estado=Plan.Estado.PENDIENTE) -> Plan:
        return Plan(id=uuid.uuid4(), estado=estado, total_estimado=Decimal('0'))

    def test_estado_de_mapea_cada_valor_a_su_clase(self):
        esperado = {Plan.Estado.PENDIENTE: Pendiente, Plan.Estado.APROBADO: Aprobado,
                    Plan.Estado.RECHAZADO: Rechazado, Plan.Estado.EXPIRADO: Expirado,
                    Plan.Estado.CANCELADO: Cancelado}
        for valor, clase in esperado.items():
            self.assertIsInstance(estado_de(valor), clase)
            self.assertEqual(estado_de(valor).codigo, valor)

    def test_pendiente_admite_todas_las_transiciones(self):
        casos = {'aprobar': Plan.Estado.APROBADO, 'rechazar': Plan.Estado.RECHAZADO,
                 'retirar': Plan.Estado.CANCELADO, 'cancelar': Plan.Estado.CANCELADO,
                 'vencer': Plan.Estado.EXPIRADO}
        for metodo, destino in casos.items():
            p = self.plan()
            getattr(p, metodo)()
            self.assertEqual(p.estado, destino)
            self.assertTrue(p.estado_patron.es_final())

    def test_la_accion_corre_con_el_estado_ya_cambiado(self):
        visto = {}
        p = self.plan()
        p.aprobar(lambda plan: visto.setdefault('estado', plan.estado))
        # El efecto ve el estado destino, para que un save() con update_fields lo persista.
        self.assertEqual(visto['estado'], Plan.Estado.APROBADO)

    def test_los_estados_finales_rechazan_toda_transicion(self):
        for estado in (Plan.Estado.APROBADO, Plan.Estado.RECHAZADO, Plan.Estado.EXPIRADO,
                       Plan.Estado.CANCELADO):
            for metodo in ('aprobar', 'rechazar', 'retirar', 'cancelar'):
                p = self.plan(estado)
                with self.assertRaises(TransicionInvalida) as error:
                    getattr(p, metodo)()
                self.assertEqual(error.exception.codigo, 'PLAN_RESPONDIDO')
                self.assertEqual(p.estado, estado)  # un intento inválido no cambia el estado

    def test_vencer_un_plan_ya_resuelto_no_hace_nada(self):
        p = self.plan(Plan.Estado.APROBADO)
        p.vencer()  # no lanza ni cambia el estado (barrido en lote tolerante)
        self.assertEqual(p.estado, Plan.Estado.APROBADO)
