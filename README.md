# ms12 — Asesoría (condicional)

Microservicio de **Acciones UD**, plataforma web de day trading del proyecto final de *Diseño Arquitectural de Software y Patrones* (Universidad Distrital).

Implementa el **escenario 6** (comisionistas): ver [contratos.md](contratos.md) y `docs/apuntes/2026-11-15-escenario-6.md`.

| Campo | Valor |
|---|---|
| ID | ms12 |
| Dominio | Cuenta |
| Lenguaje / framework | Python · Django |
| Almacenamiento | db01 PostgreSQL (`bd_asesoria`) |
| Contratos | [contratos.md](contratos.md) |
| Estado | Implementado (15-nov): catálogo, asociación con monto de libre manejo, planes, órdenes firmadas, chat y bitácora |

## Qué hace

Gestiona la relación entre **inversionistas y comisionistas**: asociación, propuestas de estrategia, aprobación del cliente y firma de órdenes.

- Catálogo de comisionistas certificados.
- Asociación cliente–comisionista en el registro o desde el perfil; tipo de acuerdo continuo o puntual (por negociar).
- Autorización por objeto: cada comisionista ve únicamente a sus clientes.
- Consulta del perfil de inversión del cliente (riesgo y objetivos).
- Propuestas de estrategia compuestas por varias órdenes, con aprobación de un clic por parte del cliente.
- Firma de las órdenes por el comisionista y envío a ms04 mediante `OrdenFirmada`.
- Revisión de las órdenes que el cliente envía antes de su ejecución.
- Generación de órdenes a nombre del cliente cuando este lo autorizó.

## Para qué lo hace

Algunos inversionistas operan con el acompañamiento de un comisionista, que propone estrategias y firma órdenes a cambio de una parte de la comisión. Esa relación tiene reglas de autorización delicadas (un comisionista nunca debe ver a clientes ajenos) y una separación de funciones que soporta el no repudio (el comisionista propone y firma; el cliente aprueba). ms12 encapsula todo eso **fuera del núcleo de órdenes**: ms04 solo recibe `OrdenFirmada`, y si el escenario 6 se recorta, el servicio se retira sin modificar el núcleo.

## Cómo lo hace

**Stack previsto**

- Django + **Django REST Framework**, con permisos por objeto mediante `django-guardian` o `rules`, para expresar en un solo lugar que "este comisionista solo ve a sus clientes".
- Cliente de RabbitMQ para publicar y consumir eventos.

**Flujo de una propuesta**

1. El comisionista crea una propuesta con varias órdenes (`PropuestaCreada`).
2. El cliente la aprueba con un clic (`PropuestaAprobada`) o la rechaza.
3. El comisionista firma las órdenes; ms12 publica `OrdenFirmada` y ms04 continúa el ciclo de vida de la orden.

**Revisión de órdenes del cliente:** ms12 consume `OrdenCreada` de ms04 para listar las órdenes que el comisionista debe revisar.

**Datos**

| Almacén | Contenido |
|---|---|
| db01 · `bd_asesoria` | asociaciones, perfiles de inversión, propuestas, firmas, outbox |

**Eventos**

- Publica: `AsociacionCreada`, `PropuestaCreada`, `PropuestaAprobada`, `OrdenFirmada`.
- Consume: `OrdenCreada` (ms04).

**Principios de diseño**

| Principio | Qué facilita |
|---|---|
| Autorización a nivel de objeto | Las reglas de acceso del comisionista viven en un solo lugar. |
| Separación de funciones | El comisionista propone y firma; el cliente aprueba. |
| Desacoplamiento del núcleo | ms04 no conoce las reglas de asesoría. |
| Aislamiento del alcance | Si el escenario 6 se recorta, el servicio se retira sin tocar ms04. |
| Patrón State (ciclo de la propuesta) | El ciclo de vida del plan y sus transiciones válidas viven en `asesoria/estados.py`; un plan nunca queda en un estado imposible. |

**Patrón State (ciclo de vida de la propuesta).** El plan recorre `PENDIENTE → APROBADO / RECHAZADO / EXPIRADO / CANCELADO`, con transiciones que dependen del actor (el comisionista propone y retira; el cliente aprueba o rechaza; el sistema la hace vencer; terminar la asociación la cancela). Cada estado es una clase en `asesoria/estados.py` que sabe qué transiciones admite, y el modelo `Plan` es el *Context* que delega en el estado actual. El efecto de cada transición (firmar las órdenes, sellar fechas, escribir la bitácora, emitir los eventos) se inyecta como callback desde `servicios/reglas.py`, de modo que la máquina de estados no se acopla a la persistencia ni a la mensajería y los contratos (endpoints, eventos, respuestas) no cambian. Un intento de transición inválida sigue respondiendo `409 PLAN_RESPONDIDO`. Es el criterio común de "máquina de estados donde hay varios estados" del catálogo de patrones (ms04 orden, ms12 propuesta).

## Pendientes

- **PV-08:** alcance del escenario 6 tras la negociación con el cliente.
- Aun si se recorta, el estado "Firmada por Comisionista" y la división 60/40 de comisiones aparecen en el enunciado fuera del escenario.

## Ejecución local

Esqueleto generado con `django-admin startproject config .` (Django 6.1.2) y la app `asesoria`.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py test        # pruebas
python manage.py runserver   # levanta el servicio en http://localhost:8000
```

Requiere Python 3.12 o superior. Por ahora usa SQLite; la conexión a db01 (PostgreSQL) se configura al implementar.

## Referencias

- Catálogo de arquitectura, sección 2.3.
- [contratos.md](contratos.md)

## Calidad y pruebas

```bash
make calidad        # compileall + Ruff + Pylint + pruebas (cobertura >= 80 %)
python postman/simulador.py 18199 &   # ms01 y ms04 simulados
MS01_URL=http://127.0.0.1:18199 MS04_URL=http://127.0.0.1:18199 python manage.py runserver 8112
make integracion MS12_URL=http://127.0.0.1:8112
```

**Última verificación (22-nov, patrón State).** `make calidad` local: compileall, Ruff (sin hallazgos), Pylint 10.00/10, 31 pruebas (incluye `EstadoPlanTests` para las transiciones del patrón State), cobertura 94 % (`estados.py` y `models.py` al 100 %). Verificación funcional **de solo lectura** contra la VPS (`ubuntu@172.195.105.49`), sin cambios ni despliegues en el servidor: `acciones-ud-ms12` y su publicador en ejecución; `GET /salud` → `200 {"servicio": "ms12", "estado": "ok"}`; las rutas `/asesoria/planes`, `/asesoria/planes/{planId}/aprobar|rechazar|retirar` siguen publicadas en `/docs/openapi.json`; migraciones al día (`No migrations to apply`).

## Licencia

Software propietario. © 2026 Daniel Mateo Ballesteros Molina, Carlos Alberto Barriga Gamez, Laura Culma y Alejandro Nuñez. Todos los derechos reservados.

No se permite usar, copiar, modificar, distribuir ni desplegar este código sin autorización escrita de los titulares. El docente y los evaluadores de la Universidad Distrital pueden consultarlo y ejecutarlo para revisarlo y calificarlo. Las dependencias de terceros conservan sus propias licencias. Las condiciones completas están en [`LICENSE`](LICENSE).
