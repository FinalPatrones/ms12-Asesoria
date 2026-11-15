"""Simulador de ms01 y ms04 (/interno/*) para correr la colección Postman de ms12 en local.

    python postman/simulador.py 18199

Comisionista fijo 33333333-…; ms04 previsualiza AAPL a USD 102 por acción (con comisión)
y dice que el cliente tiene saldo, salvo el ticker POBRE.
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

COMISIONISTA = {
    'id': '33333333-3333-4333-8333-333333333333', 'nombre': 'Carlos', 'apellido': 'Ruiz', 'estado': 'ACTIVO',
    'certificacion': {'numero': 'AMV-2026-0001', 'entidad': 'AMV', 'vigenteHasta': '2030-01-01'},
    'desde': '2026-10-01T00:00:00Z',
    'avatar': {'tipo': 'PREDETERMINADO', 'color': '#1F6FEB',
               'url': '/api/usuarios/33333333-3333-4333-8333-333333333333/avatar?v=p1'},
}


class Manejador(BaseHTTPRequestHandler):
    def _responder(self, estado, cuerpo):
        datos = json.dumps(cuerpo).encode()
        self.send_response(estado)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self):  # noqa: N802
        url = urlparse(self.path)
        if url.path == '/interno/comisionistas':
            return self._responder(200, [COMISIONISTA])
        if url.path.startswith('/interno/comisionistas/'):
            encontrado = url.path.rsplit('/', 1)[1] == COMISIONISTA['id']
            return self._responder(200 if encontrado else 404, COMISIONISTA if encontrado else {})
        if url.path.endswith('/contacto'):
            return self._responder(200, {'usuarioId': url.path.split('/')[3], 'nombre': 'Ana Pérez'})
        if url.path.startswith('/interno/usuarios/') and url.path.endswith('/avatar'):
            uid = url.path.split('/')[3]
            return self._responder(200, {'tipo': 'PREDETERMINADO', 'color': '#2DA44E',
                                         'url': f'/api/usuarios/{uid}/avatar?v=p1'})
        if url.path == '/interno/ordenes':
            ids = parse_qs(url.query).get('ids', [''])[0].split(',')
            return self._responder(200, [{'usuarioId': None, 'comisionistaId': COMISIONISTA['id'],
                                          'orden': {'id': i, 'estado': 'ENVIADA', 'motivo': None,
                                                    'cantidadEjecutada': 0, 'precioPromedio': None}}
                                         for i in ids if i])
        return self._responder(404, {})

    def do_POST(self):  # noqa: N802
        largo = int(self.headers.get('Content-Length') or 0)
        cuerpo = json.loads(self.rfile.read(largo) or b'{}')
        if self.path == '/interno/ordenes/previsualizar':
            orden = cuerpo.get('orden', {})
            ticker = str(orden.get('ticker', '')).upper()
            total = 102 * int(orden.get('cantidad', 0))
            return self._responder(200, {'ticker': ticker, 'mercadoCodigo': 'NASDAQ', 'totalEstimado': f'{total}.00',
                                         'suficiente': ticker != 'POBRE', 'disponible': '10000.00'})
        return self._responder(404, {})

    def log_message(self, *_args):
        pass


if __name__ == '__main__':
    HTTPServer(('127.0.0.1', int(sys.argv[1]) if len(sys.argv) > 1 else 18199), Manejador).serve_forever()
