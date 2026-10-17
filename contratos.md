# Contratos — ms12 Asesoría (condicional)

> **Estado: borrador.** Solo se enuncian los endpoints y eventos que debe tener el servicio. Los esquemas de petición y respuesta, los códigos de error y el versionado se definirán durante el desarrollo. El alcance depende del escenario 6.

**Convenciones de rutas**

- Las rutas públicas se exponen como `/api/<ruta>` a través de inf01 (Nginx) y requieren el JWT emitido por ms01.

## Endpoints REST

| Método | Ruta | Acceso | Descripción |
|---|---|---|---|
| GET | `/comisionistas` | JWT | Catálogo de comisionistas certificados. |
| POST, DELETE | `/asesoria/asociaciones` | JWT · inversionista | Crea o termina la asociación con un comisionista. |
| GET | `/asesoria/clientes` | JWT · comisionista | Cartera del comisionista. |
| GET | `/asesoria/clientes/{id}/perfil-inversion` | JWT · comisionista (solo sus clientes) | Perfil de riesgo y objetivos del cliente. |
| GET, POST | `/asesoria/propuestas` | JWT | Lista o crea propuestas de estrategia. |
| POST | `/asesoria/propuestas/{id}/aprobar` | JWT · inversionista | Aprobación con un clic. |
| POST | `/asesoria/propuestas/{id}/rechazar` | JWT · inversionista | Rechazo de la propuesta. |
| GET | `/asesoria/ordenes/por-revisar` | JWT · comisionista | Órdenes de clientes pendientes de revisión. |
| POST | `/asesoria/ordenes/{id}/firmar` | JWT · comisionista | Firma del comisionista; publica `OrdenFirmada`. |

> `/comisionistas/me/liquidaciones` pertenece a ms06. En inf01, `/api/comisionistas` va a ms12 salvo esa subruta.

## Eventos publicados (RabbitMQ, con outbox)

| Evento | Canal | Consumidores |
|---|---|---|
| `AsociacionCreada` | `/soporte` | ms08, ms09 |
| `PropuestaCreada` | `/soporte` | ms08, ms09 |
| `PropuestaAprobada` | `/soporte` | ms08, ms09 |
| `OrdenFirmada` | `/critico` → `/soporte` | ms04, ms09 |

## Eventos consumidos

| Evento | Publicador | Efecto en ms12 |
|---|---|---|
| `OrdenCreada` | ms04 | Agrega la orden a la lista por revisar del comisionista. |
