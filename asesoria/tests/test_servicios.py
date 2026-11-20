import uuid
from unittest import mock

import httpx
from django.test import TestCase, override_settings

from asesoria.models import EventoOutbox
from asesoria.servicios import externos, publicador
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
