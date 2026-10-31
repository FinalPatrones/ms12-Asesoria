# Endpoints — ms12 Asesoría (condicional)

Documentación de los endpoints del microservicio **ms12 · Asesoría** (dominio *Cuenta*
de *Acciones UD*). La especificación formal está en [`openapi.yaml`](./openapi.yaml)
(OpenAPI 3.0.3); este README la resume en lenguaje llano.

> ⚠️ **Servicio condicional.** Su alcance depende de la negociación del **escenario 6**
> (comisionistas). Si el escenario se recorta, el servicio se retira sin tocar el núcleo
> de órdenes (ms04).
>
> **Estado: borrador.** Los esquemas del `openapi.yaml` son una propuesta a partir de
> [`../../contratos.md`](../../contratos.md), el [README del servicio](../../README.md) y
> el catálogo de arquitectura; se ajustarán durante el desarrollo.

## Qué hace el servicio

Gestiona la relación entre **inversionistas y comisionistas**: catálogo de comisionistas
certificados, asociación cliente–comisionista, propuestas de estrategia (compuestas por
varias órdenes), aprobación con un clic del cliente, y revisión y firma de órdenes por el
comisionista. Al firmar, ms12 publica `OrdenFirmada` y ms04 continúa el ciclo de vida de
la orden; ms04 no conoce las reglas de asesoría.

## Convenciones

- **Rutas públicas** (`/comisionistas`, `/asesoria/*`): se exponen como `/api/<ruta>` a
  través de inf01 (Nginx) y **requieren el JWT** emitido por ms01, en
  `Authorization: Bearer <token>`.
- **Autorización por objeto:** cada comisionista ve únicamente a sus clientes. El acceso a
  un recurso ajeno responde **403**.
- **Separación de funciones:** el comisionista *propone* y *firma*; el cliente *aprueba*.
  Ninguno hace las dos cosas (base del no repudio).
- En inf01, `/api/comisionistas` va a ms12, **salvo** `/comisionistas/me/liquidaciones`,
  que pertenece a ms06.

## Roles

- **inversionista:** crea/termina asociaciones, aprueba o rechaza propuestas.
- **comisionista:** consulta su cartera y los perfiles de sus clientes, crea propuestas,
  revisa y firma órdenes.

## Resumen de endpoints

| Método | Ruta | Acceso | Descripción |
|---|---|---|---|
| GET | `/comisionistas` | JWT | Catálogo de comisionistas certificados. |
| POST · DELETE | `/asesoria/asociaciones` | JWT · inversionista | Crea o termina la asociación con un comisionista. |
| GET | `/asesoria/clientes` | JWT · comisionista | Cartera del comisionista. |
| GET | `/asesoria/clientes/{id}/perfil-inversion` | JWT · comisionista (solo sus clientes) | Perfil de riesgo y objetivos del cliente. |
| GET · POST | `/asesoria/propuestas` | JWT | Lista o crea propuestas de estrategia. |
| POST | `/asesoria/propuestas/{id}/aprobar` | JWT · inversionista | Aprobación con un clic. |
| POST | `/asesoria/propuestas/{id}/rechazar` | JWT · inversionista | Rechazo de la propuesta. |
| GET | `/asesoria/ordenes/por-revisar` | JWT · comisionista | Órdenes de clientes pendientes de revisión. |
| POST | `/asesoria/ordenes/{id}/firmar` | JWT · comisionista | Firma del comisionista; publica `OrdenFirmada`. |

## Detalle

### GET `/comisionistas`

Catálogo de comisionistas certificados. **200:** `{ "comisionistas": [ ... ] }` con `id`,
`nombre`, `certificacion` y `activo`.

### POST · DELETE `/asesoria/asociaciones`

- **POST** (inversionista): crea la asociación con un comisionista. Cuerpo:
  `comisionista_id` (requerido) y `tipo_acuerdo` (`continuo` | `puntual`). **201** devuelve
  la `Asociacion`; **409** si ya existe. Publica `AsociacionCreada`.
- **DELETE** (inversionista): termina la asociación; query `comisionista_id`. **204** sin
  cuerpo; **404** si no existe.

### GET `/asesoria/clientes`

Cartera del comisionista autenticado (solo sus clientes). **200:**
`{ "clientes": [ ClienteResumen ] }`.

### GET `/asesoria/clientes/{id}/perfil-inversion`

Perfil de riesgo y objetivos del cliente indicado. El comisionista solo puede consultar a
sus clientes (**403** en caso contrario). **200:** `PerfilInversion` con `nivel_riesgo`
(`conservador` | `moderado` | `agresivo`), `objetivos` y `horizonte`.

### GET · POST `/asesoria/propuestas`

- **GET:** lista las propuestas visibles para el usuario (query opcional `estado`).
- **POST** (comisionista): crea una propuesta de estrategia con varias órdenes para un
  cliente. Cuerpo: `cliente_id`, `descripcion` y `ordenes[]` (cada orden: `ticker`,
  `tipo`, `lado`, `cantidad`, `precio_limite`). **201** devuelve la `Propuesta`. Publica
  `PropuestaCreada`.

### POST `/asesoria/propuestas/{id}/aprobar`

Aprobación con un clic por parte del inversionista. **200** devuelve la `Propuesta`
(`estado: aprobada`); **409** si no está en estado aprobable. Publica `PropuestaAprobada`.

### POST `/asesoria/propuestas/{id}/rechazar`

Rechazo por parte del inversionista (cuerpo opcional con `motivo`). **200** devuelve la
`Propuesta` (`estado: rechazada`); **409** si no está en estado rechazable.

### GET `/asesoria/ordenes/por-revisar`

Órdenes de los clientes del comisionista pendientes de revisión. La lista se alimenta del
evento `OrdenCreada` publicado por ms04. **200:** `{ "ordenes": [ OrdenPorRevisar ] }`.

### POST `/asesoria/ordenes/{id}/firmar`

El comisionista firma la orden del cliente. **200** devuelve la `Firma`; **409** si la
orden no está en estado firmable. Publica `OrdenFirmada` y ms04 continúa el ciclo de vida.

## Eventos

### Publicados (RabbitMQ, con outbox)

| Evento | Canal | Consumidores |
|---|---|---|
| `AsociacionCreada` | `/soporte` | ms08, ms09 |
| `PropuestaCreada` | `/soporte` | ms08, ms09 |
| `PropuestaAprobada` | `/soporte` | ms08, ms09 |
| `OrdenFirmada` | `/critico` → `/soporte` | ms04, ms09 |

### Consumidos

| Evento | Publicador | Efecto en ms12 |
|---|---|---|
| `OrdenCreada` | ms04 | Agrega la orden a la lista por revisar del comisionista. |

## Autenticación

Todas las rutas requieren un **JWT válido emitido por ms01** en
`Authorization: Bearer <token>`. Falta o token inválido → **401**; acceso a un recurso de
otro usuario/cliente → **403**.

## Cómo visualizar el contrato

El archivo [`openapi.yaml`](./openapi.yaml) puede abrirse en cualquier visor de OpenAPI
(Swagger UI, Redoc o el editor de Swagger). El repositorio del frontend ya incluye los
recursos de Swagger UI en `FrontEnd/docs/swagger-ui`.

## Referencias

- [`../../contratos.md`](../../contratos.md) — borrador de contratos (endpoints y eventos).
- [`../../README.md`](../../README.md) — propósito, flujo de propuestas y principios de diseño.
- Catálogo de arquitectura, sección 2.3 (ms12).
