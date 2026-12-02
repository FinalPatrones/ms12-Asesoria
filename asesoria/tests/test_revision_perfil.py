"""Revisión de órdenes del cliente (HU-62), perfil de inversión (HU-65) y comisiones (HU-56)."""
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from asesoria.models import Asociacion, Bitacora, OrdenFirmada, PerfilInversion, SolicitudRevision
from asesoria.servicios import externos, tiempo_real

from .test_api import COM, INV, OTRO_COM, OTRO_INV, Base, vista

ORDEN = {'ticker': 'aapl', 'lado': 'COMPRA', 'tipo': 'LIMIT', 'cantidad': 5, 'precioLimite': '190.50',
         'nota': 'Quiero entrar antes de resultados'}
# 3.000 USD ≈ 5,36 salarios mínimos (Medio) y 1 dependiente (Medio) → MODERADO.
PERFIL = {'ingresoMensualUsd': '3000', 'dependientes': 1, 'horizonte': 'MEDIANO',
          'objetivos': ['Crecimiento', 'Jubilación'], 'toleranciaPerdida': 15, 'notas': 'Prefiero tecnología'}


class RevisionTests(Base):
    def setUp(self):
        super().setUp()
        self.avisos = mock.patch.object(tiempo_real, 'publicar').start()

    def solicitar(self, cuerpo=None):
        with self.captureOnCommitCallbacks(execute=True):
            r = self.inv('POST', '/asesoria/solicitudes', cuerpo or ORDEN)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def test_el_cliente_envia_a_revision_sin_tocar_ms04_ni_el_monto(self):
        self.asociar(monto='100')
        s = self.solicitar()
        self.assertEqual(s['estado'], 'PENDIENTE')
        self.assertEqual((s['ticker'], s['tipo'], s['precioLimite']), ('AAPL', 'LIMIT', '190.50'))
        self.assertEqual(s['nota'], 'Quiero entrar antes de resultados')
        self.assertIsNone(s['ordenId'])
        self.assertEqual(self.eventos('OrdenFirmada'), [])
        self.assertEqual(self.eventos('RevisionSolicitada')[0]['solicitudId'], s['id'])
        self.assertTrue(Bitacora.objects.filter(accion='REVISION_SOLICITADA').exists())
        self.avisos.assert_called_once()
        self.assertEqual(self.avisos.call_args.args[:2], (COM, 'asesoria.revision'))
        enviado = self.ms04.call_args.args[1]
        self.assertEqual((enviado['ticker'], enviado['precioLimite']), ('AAPL', '190.50'))

    def test_sin_comisionista_o_datos_malos(self):
        r = self.inv('POST', '/asesoria/solicitudes', ORDEN)
        self.assertEqual(r.status_code, 404)
        self.asociar()
        r = self.inv('POST', '/asesoria/solicitudes', {**ORDEN, 'nota': 'x' * 501})
        self.assertEqual(r.json()['errores'], {'nota': 'hasta 500 caracteres'})
        r = self.inv('POST', '/asesoria/solicitudes', {**ORDEN, 'lado': 'OTRO'})
        self.assertIn('lado', r.json()['errores'])
        self.ms04.return_value = vista(suficiente=False)
        self.assertEqual(self.inv('POST', '/asesoria/solicitudes', ORDEN).json()['error'], 'FONDOS_INSUFICIENTES')
        self.assertEqual(self.com('POST', '/asesoria/solicitudes', ORDEN).status_code, 403)

    def test_cola_del_comisionista_y_firma(self):
        self.asociar(monto='100')
        s = self.solicitar()
        cola = self.com('GET', '/asesoria/solicitudes', estado='PENDIENTE').json()['solicitudes']
        self.assertEqual([c['id'] for c in cola], [s['id']])
        self.assertEqual(cola[0]['clienteNombre'], 'Ana Pérez')
        self.ms04.return_value = vista(total='980.00')
        with self.captureOnCommitCallbacks(execute=True):
            r = self.com('POST', f"/asesoria/solicitudes/{s['id']}/firmar")
        self.assertEqual(r.status_code, 200, r.content)
        firmada = r.json()
        self.assertEqual((firmada['estado'], firmada['totalEstimado']), ('FIRMADA', '980.00'))
        evento = self.eventos('OrdenFirmada')[0]
        self.assertEqual((evento['origen'], evento['solicitudId'], evento['ordenId']),
                         ('REVISION', s['id'], firmada['ordenId']))
        orden = OrdenFirmada.objects.get(pk=firmada['ordenId'])
        self.assertEqual(orden.origen, OrdenFirmada.Origen.REVISION)
        # La decidió el cliente: no consume el monto de libre manejo.
        self.assertEqual(Asociacion.objects.get().monto_usado, Decimal('0'))
        self.assertEqual(self.avisos.call_args.args[0], INV)
        again = self.com('POST', f"/asesoria/solicitudes/{s['id']}/firmar")
        self.assertEqual(again.json()['error'], 'REVISION_RESPONDIDA')

    def test_firma_sin_fondos_queda_pendiente(self):
        self.asociar()
        s = self.solicitar()
        self.ms04.return_value = vista(suficiente=False)
        r = self.com('POST', f"/asesoria/solicitudes/{s['id']}/firmar")
        self.assertEqual(r.json()['error'], 'FONDOS_INSUFICIENTES')
        self.assertEqual(SolicitudRevision.objects.get().estado, 'PENDIENTE')

    def test_rechazo_exige_justificacion(self):
        self.asociar()
        s = self.solicitar()
        ruta = f"/asesoria/solicitudes/{s['id']}/rechazar"
        self.assertEqual(self.com('POST', ruta, {'motivo': ' '}).json()['errores'], {'motivo': 'de 3 a 300 caracteres'})
        r = self.com('POST', ruta, {'motivo': 'El precio límite está muy lejos del mercado'})
        self.assertEqual((r.json()['estado'], r.json()['motivoRechazo']),
                         ('RECHAZADA', 'El precio límite está muy lejos del mercado'))
        self.assertEqual(self.eventos('RevisionRechazada')[0]['motivo'],
                         'El precio límite está muy lejos del mercado')
        self.assertEqual(self.eventos('OrdenFirmada'), [])

    def test_otro_comisionista_no_la_ve(self):
        self.asociar()
        s = self.solicitar()
        self.assertEqual(self.com('GET', '/asesoria/solicitudes', usuario=OTRO_COM).json()['solicitudes'], [])
        r = self.com('POST', f"/asesoria/solicitudes/{s['id']}/firmar", usuario=OTRO_COM)
        self.assertEqual(r.status_code, 404)

    def test_el_cliente_cancela_y_ve_las_suyas(self):
        self.asociar()
        s = self.solicitar()
        mias = self.inv('GET', '/asesoria/solicitudes').json()['solicitudes']
        self.assertNotIn('clienteNombre', mias[0])
        r = self.inv('POST', f"/asesoria/solicitudes/{s['id']}/cancelar")
        self.assertEqual(r.json()['estado'], 'CANCELADA')
        self.assertEqual(self.inv('GET', '/asesoria/solicitudes', usuario=OTRO_INV).json()['solicitudes'], [])

    def test_vence_sin_respuesta(self):
        self.asociar()
        s = self.solicitar()
        SolicitudRevision.objects.update(vence_en=timezone.now() - timedelta(minutes=1))
        r = self.com('POST', f"/asesoria/solicitudes/{s['id']}/firmar")
        self.assertEqual(r.json()['error'], 'REVISION_RESPONDIDA')
        self.assertEqual(self.com('GET', '/asesoria/solicitudes').json()['solicitudes'][0]['estado'], 'EXPIRADA')

    def test_terminar_la_asociacion_cancela_las_pendientes(self):
        self.asociar()
        s = self.solicitar()
        self.inv('DELETE', '/asesoria/asociacion', {'motivo': 'Cambio'})
        self.assertEqual(SolicitudRevision.objects.get(pk=s['id']).estado, 'CANCELADA')
        r = self.com('POST', f"/asesoria/solicitudes/{s['id']}/firmar")
        self.assertEqual(r.json()['error'], 'REVISION_RESPONDIDA')


class PerfilInversionTests(Base):
    def setUp(self):
        super().setUp()
        self.avisos = mock.patch.object(tiempo_real, 'publicar').start()

    def test_sin_perfil(self):
        self.assertEqual(self.inv('GET', '/asesoria/perfil-inversion').json(),
                         {'actual': None, 'historial': [], 'salarioMinimoUsd': '560.10'})

    def test_versiones_y_aviso_al_comisionista(self):
        r = self.inv('PUT', '/asesoria/perfil-inversion', PERFIL)
        self.assertEqual(r.json()['actual']['version'], 1)
        self.assertEqual(r.json()['actual']['nivelRiesgo'], 'MODERADO')
        self.avisos.assert_not_called()  # sin comisionista no hay a quién avisar
        self.asociar()
        # El nivel no lo elige el cliente: con más de 10 salarios y sin dependientes es Alto.
        with self.captureOnCommitCallbacks(execute=True):
            r = self.inv('PUT', '/asesoria/perfil-inversion',
                         {**PERFIL, 'ingresoMensualUsd': 7000, 'dependientes': 0, 'nivelRiesgo': 'CONSERVADOR'})
        datos = r.json()
        self.assertEqual(datos['actual']['nivelRiesgo'], 'AGRESIVO')
        self.assertEqual(datos['actual']['evaluacion'], {
            'salarioMinimoUsd': '560.10', 'ingresoEnSalariosMinimos': '12.50',
            'factores': {'ingresos': {'nivel': 'ALTO', 'peso': 60}, 'dependientes': {'nivel': 'ALTO', 'peso': 40}},
            'puntaje': '3.00', 'nivel': 'ALTO'})
        self.assertEqual((datos['actual']['ingresoMensualUsd'], datos['actual']['dependientes']), ('7000.00', 0))
        self.assertEqual([v['version'] for v in datos['historial']], [2, 1])
        self.assertEqual(self.avisos.call_args.args[:2], (COM, 'asesoria.perfilInversion'))
        self.assertTrue(Bitacora.objects.filter(accion='PERFIL_INVERSION_ACTUALIZADO').exists())
        self.assertEqual([e['versionPerfil'] for e in self.eventos('PerfilInversionActualizado')], [1, 2])
        # El comisionista lo consulta; otro comisionista no.
        cliente = self.com('GET', f'/asesoria/clientes/{INV}/perfil-inversion').json()
        self.assertEqual(cliente['actual']['version'], 2)
        self.assertEqual(self.com('GET', f'/asesoria/clientes/{INV}/perfil-inversion', usuario=OTRO_COM).status_code,
                         404)

    def test_validacion(self):
        r = self.inv('PUT', '/asesoria/perfil-inversion', {'horizonte': 'Y', 'objetivos': [],
                                                          'toleranciaPerdida': 101, 'notas': 'n' * 1001})
        self.assertEqual(set(r.json()['errores']),
                         {'ingresoMensualUsd', 'dependientes', 'horizonte', 'objetivos', 'toleranciaPerdida', 'notas'})
        r = self.inv('PUT', '/asesoria/perfil-inversion', {**PERFIL, 'toleranciaPerdida': True})
        self.assertIn('toleranciaPerdida', r.json()['errores'])
        for ingreso in (-1, '100000000.01', '12.345', 'abc', True, None, 'NaN', [1]):
            r = self.inv('PUT', '/asesoria/perfil-inversion', {**PERFIL, 'ingresoMensualUsd': ingreso})
            self.assertEqual(set(r.json()['errores']), {'ingresoMensualUsd'}, ingreso)
        for dependientes in (-1, 31, 1.5, '2', True, None):
            r = self.inv('PUT', '/asesoria/perfil-inversion', {**PERFIL, 'dependientes': dependientes})
            self.assertEqual(set(r.json()['errores']), {'dependientes'}, dependientes)
        self.assertEqual(PerfilInversion.objects.count(), 0)

    def test_el_comisionista_asociado_confirma_los_dependientes(self):
        ruta = f'/asesoria/clientes/{INV}/perfil-inversion/confirmar-dependientes'
        self.asociar()
        self.assertEqual(self.com('POST', ruta).json()['error'], 'SIN_PERFIL')
        self.inv('PUT', '/asesoria/perfil-inversion', PERFIL)
        # Solo el comisionista vigente del cliente, y solo con POST.
        self.assertEqual(self.com('POST', ruta, usuario=OTRO_COM).status_code, 404)
        self.assertEqual(self.inv('POST', ruta).status_code, 403)
        self.assertEqual(self.com('GET', ruta).status_code, 405)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.com('POST', ruta)
        self.assertEqual(r.status_code, 200, r.content)
        confirmados = r.json()['actual']['dependientesConfirmados']
        self.assertEqual(confirmados['por'], str(COM))
        self.assertEqual(self.avisos.call_args.args[:2], (INV, 'asesoria.perfilInversion'))
        self.assertTrue(Bitacora.objects.filter(accion='DEPENDIENTES_CONFIRMADOS').exists())
        # Confirmar otra vez no cambia nada.
        self.assertEqual(self.com('POST', ruta).json()['actual']['dependientesConfirmados'], confirmados)
        self.assertEqual(Bitacora.objects.filter(accion='DEPENDIENTES_CONFIRMADOS').count(), 1)
        # Versión nueva con los mismos dependientes: la confirmación se conserva.
        r = self.inv('PUT', '/asesoria/perfil-inversion', {**PERFIL, 'horizonte': 'LARGO'})
        self.assertEqual(r.json()['actual']['dependientesConfirmados'], confirmados)
        # Si cambian, hay que volver a confirmarlos.
        r = self.inv('PUT', '/asesoria/perfil-inversion', {**PERFIL, 'dependientes': 3})
        self.assertIsNone(r.json()['actual']['dependientesConfirmados'])
        self.assertEqual(r.json()['actual']['nivelRiesgo'], 'MODERADO')  # Medio (60 %) + Bajo (40 %) = 1,6

    def test_version_anterior_sin_factores(self):
        # Un perfil guardado antes del modelo ponderado conserva su nivel y no trae evaluación.
        PerfilInversion.objects.create(inversionista_id=INV, version=1, nivel_riesgo='AGRESIVO', horizonte='LARGO',
                                       objetivos=['Crecer'], tolerancia_perdida=30)
        actual = self.inv('GET', '/asesoria/perfil-inversion').json()['actual']
        self.assertEqual((actual['nivelRiesgo'], actual['evaluacion'], actual['dependientes']),
                         ('AGRESIVO', None, None))
        self.asociar()
        self.assertEqual(self.com('POST', f'/asesoria/clientes/{INV}/perfil-inversion/confirmar-dependientes')
                         .json()['error'], 'SIN_PERFIL')

    def test_conflicto_de_version(self):
        with mock.patch.object(PerfilInversion.objects, 'create', side_effect=__import__('django').db.IntegrityError):
            r = self.inv('PUT', '/asesoria/perfil-inversion', PERFIL)
        self.assertEqual(r.json()['error'], 'CONFLICTO')


class ComisionesTests(Base):
    def firmar(self, total='500.00'):
        self.ms04.return_value = vista(total=total)
        r = self.com('POST', f'/asesoria/clientes/{INV}/ordenes', {'ticker': 'AAPL', 'lado': 'COMPRA', 'cantidad': 2})
        return r.json()['orden']['ordenId']

    def test_resumen_por_cliente_y_mes(self):
        self.asociar(monto='5000')
        cobrada, sin_cobro = self.firmar(), self.firmar()
        self.comisiones.return_value = {cobrada: {'base': '500', 'porcentaje': '1', 'total': '5',
                                                  'parteAccionesUd': '2', 'parteComisionista': '3'}}
        r = self.com('GET', '/asesoria/comisiones')
        self.assertEqual(r.status_code, 200, r.content)
        datos = r.json()
        self.assertEqual(datos['total'], {'ordenes': 2, 'cobradas': 1, 'comisionTotal': '5.00',
                                          'parteComisionista': '3.00', 'porLiquidar': '3.00', 'liquidado': '0.00'})
        self.assertEqual(datos['porCliente'][0]['clienteNombre'], 'Ana Pérez')
        self.assertEqual(datos['porMes'][0]['periodo'], timezone.localtime().strftime('%Y-%m'))
        por_orden = {f['ordenId']: f['liquidacion'] for f in datos['ordenes']}
        self.assertEqual(por_orden, {cobrada: 'POR_LIQUIDAR', sin_cobro: 'SIN_COBRO'})
        self.assertFalse(datos['truncado'])

    def test_lo_pagado_por_un_administrador_queda_liquidado(self):
        self.asociar(monto='5000')
        pagada, parcial, pendiente = self.firmar(), self.firmar(), self.firmar()
        liquidacion = str(uuid.uuid4())
        cobro = {'base': '500', 'porcentaje': '1', 'total': '5', 'parteAccionesUd': '2', 'parteComisionista': '3'}
        self.comisiones.return_value = {
            pagada: {**cobro, 'parteLiquidada': '3.00', 'liquidacionId': liquidacion},
            parcial: {**cobro, 'parteLiquidada': '1.00', 'liquidacionId': liquidacion},
            pendiente: {**cobro, 'parteLiquidada': 0, 'liquidacionId': None},
        }
        datos = self.com('GET', '/asesoria/comisiones').json()
        self.assertEqual(datos['total']['parteComisionista'], '9.00')
        self.assertEqual((datos['total']['liquidado'], datos['total']['porLiquidar']), ('4.00', '5.00'))
        filas = {f['ordenId']: f for f in datos['ordenes']}
        self.assertEqual({o: f['liquidacion'] for o, f in filas.items()},
                         {pagada: 'LIQUIDADA', parcial: 'PARCIAL', pendiente: 'POR_LIQUIDAR'})
        self.assertEqual(filas[pagada]['comision']['liquidacionId'], liquidacion)
        self.assertEqual(filas[pendiente]['comision']['parteLiquidada'], '0.00')
        self.assertIsNone(filas[pendiente]['comision']['liquidacionId'])

    def test_filtro_de_fechas_y_permisos(self):
        self.asociar()
        self.firmar()
        manana = (timezone.localdate() + timedelta(days=1)).isoformat()
        self.assertEqual(self.com('GET', '/asesoria/comisiones', desde=manana).json()['ordenes'], [])
        hoy = timezone.localdate().isoformat()
        self.assertEqual(len(self.com('GET', '/asesoria/comisiones', desde=hoy, hasta=hoy).json()['ordenes']), 1)
        self.assertEqual(self.com('GET', '/asesoria/comisiones', desde='ayer').json()['errores'],
                         {'desde': 'fecha AAAA-MM-DD'})
        self.assertEqual(self.com('GET', '/asesoria/comisiones', desde=manana, hasta=hoy).status_code, 400)
        self.assertEqual(self.com('GET', '/asesoria/comisiones', usuario=OTRO_COM).json()['ordenes'], [])
        self.assertEqual(self.inv('GET', '/asesoria/comisiones').status_code, 403)

    def test_ms06_se_consulta_en_lotes(self):
        ids = [uuid.uuid4() for _ in range(230)]
        with mock.patch.object(externos, 'comisiones_ordenes', return_value={}) as ms06:
            from asesoria import vistas  # pylint: disable=import-outside-toplevel
            vistas._comisiones_por_orden(ids)  # pylint: disable=protected-access
        self.assertEqual([len(c.args[0]) for c in ms06.call_args_list], [100, 100, 30])


class AvisoEnVivoTests(TestCase):
    def setUp(self):
        tiempo_real._cliente_para.cache_clear()  # pylint: disable=protected-access
        self.addCleanup(tiempo_real._cliente_para.cache_clear)  # pylint: disable=protected-access

    def test_publica_en_el_canal_del_usuario(self):
        cliente = mock.Mock()
        with self.settings(REDIS_CACHE_URL='redis://db04:6379/0'), \
                mock.patch('redis.Redis.from_url', return_value=cliente):
            self.assertTrue(tiempo_real.publicar(COM, 'asesoria.revision', {'id': 'x'}))
        canal, cuerpo = cliente.publish.call_args.args
        self.assertEqual(canal, f'usuario.{COM}')
        self.assertEqual(json.loads(cuerpo), {'tipo': 'asesoria.revision', 'datos': {'id': 'x'}})

    def test_sin_redis_o_con_fallo(self):
        with self.settings(REDIS_CACHE_URL=''):
            self.assertFalse(tiempo_real.publicar(COM, 'asesoria.revision', {}))
        cliente = mock.Mock()
        cliente.publish.side_effect = ConnectionError('db04 caída')
        with self.settings(REDIS_CACHE_URL='redis://db04:6379/0'), \
                mock.patch('redis.Redis.from_url', return_value=cliente), \
                self.assertLogs('asesoria.servicios.tiempo_real', 'WARNING'):
            self.assertFalse(tiempo_real.publicar(COM, 'asesoria.revision', {}))
