# Contratos — ms12 Asesoría (escenario 6)

> **Estado (15-nov):** implementado. Especificación completa en `docs/endpoints/openapi.yaml`
> (servida en `/docs/openapi.json`). Rutas públicas por inf01 como `/api/<ruta>` con el JWT de
> ms01; inf01 pasa `X-Usuario-Id` y `X-Usuario-Roles`. Errores `{ error, mensaje, errores? }`.

## Reglas

- El inversionista elige un comisionista certificado (ms01) y le autoriza un **monto de libre
  manejo** (USD). Tiene a lo sumo uno vigente; el comisionista, muchos clientes.
- El comisionista solo opera para sus clientes vigentes (**autorización por objeto**: si no es
  suyo, 404) y cada orden es de un cliente. ms04 previsualiza con el saldo del cliente:
  - compra cuyo total estimado cabe en el disponible, o cualquier venta → se **firma** (publica
    `OrdenFirmada`, origen `MANDATO`) y la compra descuenta del monto;
  - compra que excede el disponible → **plan** que el cliente aprueba (se firma una orden por
    ítem, origen `PLAN`) o rechaza. Sin respuesta en 48 h (`MS12_PLAN_VIGENCIA_HORAS`) vence.
- Terminar la asociación cancela los planes pendientes. Todo queda en la bitácora.

## Endpoints REST

| Método | Ruta | Acceso | Descripción |
|---|---|---|---|
| GET | `/comisionistas` | JWT | Catálogo: identidad y certificación (ms01), perfil público y estadísticas. |
| GET | `/comisionistas/{id}` | JWT | Perfil completo. |
| GET, PUT | `/comisionistas/me/perfil` | JWT · comisionista | Perfil público: titular, biografía, experiencia, estilo, especialidades, mercados, idiomas, acepta clientes. |
| POST | `/asesoria/asociaciones` | JWT · inversionista | `{ comisionistaId, montoAutorizado, aceptaTerminos: true }` → 201; 409 `YA_TIENE_COMISIONISTA` o `NO_ACEPTA_CLIENTES`. |
| GET, PATCH, DELETE | `/asesoria/asociacion` | JWT · inversionista | La vigente con el comisionista, monto usado y disponible, no leídos y planes pendientes; cambiar el monto; terminar (`{ motivo? }`). |
| GET | `/asesoria/clientes` | JWT · comisionista | Cartera: nombre del cliente (ms01), monto, no leídos, planes pendientes, órdenes. |
| GET | `/asesoria/clientes/{id}` | JWT · comisionista (solo sus clientes) | Un cliente. |
| POST | `/asesoria/clientes/{id}/ordenes` | JWT · comisionista | `{ ticker, lado, tipo?, cantidad, precioLimite?, precioStop?, justificacion? }` → 201 `{ resultado: FIRMADA \| PLAN, orden? \| plan?, asociacion }`; 409 `FONDOS_INSUFICIENTES`; 422 `ORDEN_INVALIDA`. |
| POST | `/asesoria/clientes/{id}/planes` | JWT · comisionista | Plan de 1 a 10 órdenes (siempre pide aprobación). |
| GET, POST | `/asesoria/clientes/{id}/chat` | JWT · comisionista | Conversación con el cliente (`?desde=` para lo nuevo). |
| GET, POST | `/asesoria/chat` | JWT · inversionista | Conversación con su comisionista. |
| GET | `/asesoria/planes?estado=&cliente=` | JWT | Planes del usuario. |
| POST | `/asesoria/planes/{id}/aprobar` · `/rechazar` | JWT · inversionista | Aprobación con un clic o rechazo (`{ motivo? }`). |
| POST | `/asesoria/planes/{id}/retirar` | JWT · comisionista | Retira un plan pendiente. |
| GET | `/asesoria/ordenes?cliente=` | JWT | Órdenes firmadas con su estado en ms04 y, desde el 19-nov, `comision { base, porcentaje, total, parteAccionesUd, parteComisionista }` cobrada por ms06 (`null` mientras no se liquide). |
| GET | `/asesoria/bitacora?cliente=` | JWT | Trazabilidad de la relación. |
| GET | `/interno/asociaciones/vigente?comisionistaId=&clienteId=` | Red backend (ms01) | `{ vigente }` (AUD-232). |

## Chat en vivo (db04 → ms13 → `/ws`)

Al guardar un mensaje del chat (después del commit), ms12 lo publica en el canal Pub/Sub `usuario.{id}` de db04 (`REDIS_CACHE_URL`) del inversionista y del comisionista:

```json
{ "tipo": "chat.mensaje",
  "datos": { "id": 41, "autorId": "…", "autorRol": "COMISIONISTA", "texto": "…", "creadoEn": "…", "leidoEn": null,
             "asociacionId": "…", "inversionistaId": "…", "comisionistaId": "…" } }
```

ms13 lo reenvía tal cual a los sockets abiertos de cada uno. Es efímero (no va por RabbitMQ ni al outbox): el historial sigue en `GET …/chat`, que el frontend usa al abrir la conversación y como respaldo si el socket está caído. Sin `REDIS_CACHE_URL` o con db04 caída, el mensaje se guarda igual y solo se pierde la entrega en vivo.

## Dependencias síncronas

| Servicio | Endpoint | Para qué |
|---|---|---|
| ms01 | `GET /interno/comisionistas[/{id}]` | Identidad y certificación vigente. |
| ms04 | `POST /interno/ordenes/previsualizar` | Total estimado y saldo del cliente antes de firmar. |
| ms04 | `GET /interno/ordenes?ids=` | Estado de las órdenes firmadas. |
| ms06 | `GET /interno/comisiones/ordenes?ids=` | Comisión real de las órdenes firmadas y su reparto (19-nov). Si ms06 no responde, `comision` va en `null`. |

## Eventos publicados (outbox → `/critico`; el Shovel los copia a `/soporte`)

| Evento | Consumidores | Datos |
|---|---|---|
| `OrdenFirmada` | ms04 (AUD-214), ms09 | `ordenId` (id de la orden en ms04), `usuarioId` (cliente), `comisionistaId`, `ticker`, `mercadoCodigo`, `lado`, `tipoOrden`, `cantidad`, `precioLimite?`, `precioStop?`, `totalEstimado`, `origen` (`MANDATO` \| `PLAN`), `planId?`, `asociacionId`. |
| `AsociacionCreada`, `MandatoActualizado`, `AsociacionTerminada` | ms09 (ms08 los ignora) | Asociación, inversionista, comisionista y montos. |
| `PlanCreado`, `PlanAprobado`, `PlanRechazado` | ms09 | Plan, total estimado. |

**15-nov · avatares (AUD-232):** cada comisionista del catálogo, del perfil y de la asociación del inversionista trae `avatar: { tipo, color, url }` (de ms01); los clientes del comisionista (`/asesoria/clientes`, `/asesoria/clientes/{id}`) traen `clienteAvatar`. `null` si ms01 no responde: el frontend pinta el ícono de color.
