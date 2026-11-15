from django.urls import path

from . import vistas

urlpatterns_comisionistas = [
    path('', vistas.catalogo),
    path('me/perfil', vistas.mi_perfil),
    path('<uuid:comisionista_id>', vistas.detalle_comisionista),
]

urlpatterns_asesoria = [
    path('asociacion', vistas.mi_asociacion),
    path('asociaciones', vistas.elegir),
    path('clientes', vistas.clientes),
    path('clientes/<uuid:cliente_id>', vistas.cliente),
    path('clientes/<uuid:cliente_id>/ordenes', vistas.operar),
    path('clientes/<uuid:cliente_id>/planes', vistas.nuevo_plan),
    path('clientes/<uuid:cliente_id>/chat', vistas.chat_comisionista),
    path('planes', vistas.planes),
    path('planes/<uuid:plan_id>/aprobar', vistas.aprobar),
    path('planes/<uuid:plan_id>/rechazar', vistas.rechazar),
    path('planes/<uuid:plan_id>/retirar', vistas.retirar),
    path('ordenes', vistas.ordenes),
    path('bitacora', vistas.bitacora),
    path('chat', vistas.chat_inversionista),
]
