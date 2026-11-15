"""Rutas de ms12. inf01: /api/comisionistas/* → /comisionistas/*, /api/asesoria/* → /asesoria/*
(con JWT); /interno/* solo red backend; /docs/ solo por la IP (repositorios/CLAUDE.md §10)."""
from functools import cache
from pathlib import Path

import yaml
from django.http import HttpResponse, JsonResponse
from django.urls import include, path

from asesoria import urls as asesoria
from asesoria import vistas

ESPECIFICACION = Path(__file__).resolve().parent.parent / 'docs' / 'endpoints' / 'openapi.yaml'


def salud(_request):
    return JsonResponse({'servicio': 'ms12', 'estado': 'ok'})


@cache
def _especificacion() -> dict:
    with ESPECIFICACION.open(encoding='utf-8') as archivo:
        return yaml.safe_load(archivo)


def openapi(_request):
    return JsonResponse(_especificacion())


def swagger(_request):
    return HttpResponse("""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><title>ms12 · Asesoría · API</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.17.14/swagger-ui.css"></head>
<body><div id="swagger-ui"></div>
<script src="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.17.14/swagger-ui-bundle.js"></script>
<script>SwaggerUIBundle({url: './openapi.json', dom_id: '#swagger-ui'});</script></body></html>""")


urlpatterns = [
    path('salud', salud),
    path('docs/', swagger),
    path('docs/openapi.json', openapi),
    path('comisionistas', include(asesoria.urlpatterns_comisionistas[:1])),
    path('comisionistas/', include(asesoria.urlpatterns_comisionistas[1:])),
    path('asesoria/', include(asesoria.urlpatterns_asesoria)),
    path('interno/asociaciones/vigente', vistas.asociacion_vigente_interna),
]
