# Manual técnico — ms12 · Asesoría

## 1. Descripción general

ms12 administra la relación de asesoría entre inversionistas y comisionistas de Acciones UD. Ofrece catálogo y perfil profesional del comisionista, asociación con monto de libre manejo, propuestas de inversión, revisión y firma de órdenes, perfil de riesgo versionado, chat, bitácora y consulta de comisiones.

La identidad y certificación del comisionista proceden de ms01. ms12 decide si existe autorización para actuar por un cliente y registra la firma; ms04 ejecuta el ciclo de la orden y ms06 informa las comisiones efectivamente cobradas. La firma representa una autorización de negocio persistida y publicada como evento.

## 2. Tecnologías y arquitectura interna

| Elemento | Implementación |
|---|---|
| Runtime del contenedor | Python 3.13 slim |
| API | Django 6.1.2, vistas JSON y WSGI con Gunicorn |
| Base de datos | PostgreSQL mediante psycopg y dj-database-url; SQLite por defecto local |
| Integraciones HTTP | HTTPX |
| Mensajería | RabbitMQ con Pika; Redis Pub/Sub para avisos en vivo |
| Contrato | OpenAPI YAML, servido como JSON mediante PyYAML |
| Calidad | Django TestCase, Coverage, Ruff y Pylint con soporte Django |

Dependencias en [requirements.txt](requirements.txt); configuración de calidad en [pyproject.toml](pyproject.toml). Las vistas emplean Django directamente y un decorador propio de autorización.

| Ruta | Responsabilidad |
|---|---|
| [config](config) | Settings, WSGI y rutas generales |
| [asesoria/vistas.py](asesoria/vistas.py) | API, permisos, serialización y consultas |
| [asesoria/models.py](asesoria/models.py) | Entidades, restricciones e índices |
| [asesoria/estados.py](asesoria/estados.py) | Patrón State del plan |
| [asesoria/servicios](asesoria/servicios) | Reglas, clientes HTTP, outbox y tiempo real |
| [asesoria/management/commands](asesoria/management/commands) | Publicador independiente |
| [asesoria/migrations](asesoria/migrations) | Evolución del esquema |
| [asesoria/tests](asesoria/tests) | Pruebas de API y reglas |
| [docs/endpoints](docs/endpoints) | Especificación OpenAPI |
| [postman](postman) | Colección funcional y simulador |

La arquitectura separa vistas, servicios de dominio e infraestructura. State encapsula las transiciones del plan; las reglas ejecutan sus efectos mediante callbacks. Outbox conserva evento y cambio de negocio en la misma transacción. Redis publica después del commit, para evitar avisos de operaciones revertidas.

```mermaid
flowchart LR
  G[inf01 · identidad y roles] --> API[API Django ms12]
  API --> D[(PostgreSQL)]
  API --> U[ms01 · usuarios y certificación]
  API --> O[ms04 · previsualización y estados]
  API --> F[ms06 · comisiones]
  D --> P[Publicador outbox]
  P --> Q[RabbitMQ /critico]
  Q --> O
  API --> R[Redis Pub/Sub]
  R --> W[ms13 · WebSocket]
```

## 3. Configuración e instalación

Usar Python 3.13, como la imagen de despliegue, pip y un entorno virtual. PostgreSQL se utiliza en despliegue; sin URL de base de datos, Django usa SQLite local. RabbitMQ requiere exchange y enlaces aprovisionados. Make y Node.js/npm permiten ejecutar los objetivos de calidad e integración.

| Variable | Uso / valor predeterminado |
|---|---|
| `DJANGO_SECRET_KEY` | Secreto externo en producción; el fallback del código es solo para desarrollo |
| `DJANGO_DEBUG` | `1` por defecto; establecer `0` en producción |
| `DJANGO_ALLOWED_HOSTS` | Lista separada por comas; `localhost,127.0.0.1` |
| `DATABASE_URL` | PostgreSQL; ausencia: archivo local `db.sqlite3` |
| `MS01_URL` | `http://localhost:8101` |
| `MS04_URL` | `http://localhost:8104` |
| `MS06_URL` | `http://localhost:8106` |
| `MS12_HTTP_TIMEOUT` | Timeout HTTP: 5 s |
| `MS12_PLAN_VIGENCIA_HORAS` | Vigencia del plan: 48 h |
| `MS12_SOLICITUD_VIGENCIA_HORAS` | Vigencia de revisión: 24 h |
| `MS12_MONTO_AUTORIZADO_MAXIMO` | Tope del mandato: USD 1.000.000 |
| `RABBITMQ_URL_CRITICO` | URL AMQP del vhost `/critico` |
| `RABBITMQ_SCHEME`, `RABBITMQ_USER`, `RABBITMQ_PASSWORD`, `RABBITMQ_HOST`, `RABBITMQ_PORT` | Alternativa para construir la URL; esquema `amqp`, usuario de servicio `ms12`, host local y puerto 5672 |
| `RABBITMQ_EXCHANGE` | `acciones.eventos` |
| `MS12_OUTBOX_LOTE`, `MS12_OUTBOX_INTERVALO` | 100 eventos y espera de 1 s cuando no hay pendientes |
| `REDIS_CACHE_URL` | Conexión Redis; vacía desactiva avisos en vivo |
| `MS12_MIGRAR` | `1` aplica migraciones en el entrypoint; por defecto `0` |
| `LOG_LEVEL` | `INFO` |

Configuración completa en [settings.py](config/settings.py). Los tiempos se almacenan con zona horaria y se presentan en UTC; la conexión de base de datos utiliza `conn_max_age=600`.

Ejecución local desde la raíz; activar el entorno según el sistema operativo:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 0.0.0.0:8112
```

En otra terminal, con el mismo ambiente y RabbitMQ configurado:

```bash
python manage.py publicar_outbox
```

El servidor Django usa 8000 si no se indica puerto. El ejemplo usa 8112 para diferenciarlo de otros componentes.

El [Dockerfile](Dockerfile) expone 8000, usa UID 1001 y arranca Gunicorn con dos workers. El [entrypoint](docker-entrypoint.sh) migra solo si `MS12_MIGRAR=1`.

```bash
docker build -t acciones-ud-ms12 .
docker run --rm --name ms12 --network acciones-backend --env-file /ruta/segura/ms12.env -e MS12_MIGRAR=1 -p 8112:8000 acciones-ud-ms12
docker run --rm --name ms12-publicador --network acciones-backend --env-file /ruta/segura/ms12.env -e MS12_MIGRAR=0 acciones-ud-ms12 python manage.py publicar_outbox
```

La red y archivo de ambiente deben existir; configurar PostgreSQL y nombres resolubles desde Docker. Solo el proceso web debe aplicar migraciones al arrancar. El publicador utiliza la misma imagen y base de datos.

## 4. Funcionamiento y persistencia

### Asociación y mandato

Un inversionista mantiene como máximo una asociación vigente; un comisionista puede atender a varios clientes. La selección exige aceptar términos, indicar monto y elegir un comisionista certificado disponible. No se admite autoasociación. El monto autorizado es no negativo y su máximo es configurable.

El disponible del mandato es `max(0, monto_autorizado - monto_usado)`. El comisionista previsualiza la orden con ms04: una compra dentro del disponible se firma directamente y aumenta el monto usado; una compra que lo supera se convierte en plan. Las ventas se firman sin consumir mandato. El monto de libre manejo es una autorización, no una reserva de fondos en ms06.

Terminar la asociación conserva su historial y cancela planes y revisiones sin respuesta. Los bloqueos de filas y la unicidad condicional protegen la asociación y las actualizaciones concurrentes del mandato.

### Planes y revisión

Un plan contiene de 1 a 10 órdenes. El título admite entre 3 y 120 caracteres. Al aprobarlo, se genera una orden firmada por ítem dentro de la transacción local y se publican sus eventos mediante outbox. Las órdenes del plan usan los datos estimados guardados; la aprobación no ejecuta una nueva previsualización de cada ítem en ms12. La ejecución y sus validaciones corresponden a ms04.

```mermaid
stateDiagram-v2
  [*] --> PENDIENTE
  PENDIENTE --> APROBADO: cliente aprueba
  PENDIENTE --> RECHAZADO: cliente rechaza
  PENDIENTE --> EXPIRADO: vence plazo
  PENDIENTE --> CANCELADO: retiro o fin de asociación
```

El cliente también envía una orden a revisión. Se previsualiza al crear la solicitud, pero no se registra en ms04 ni reserva saldo. El comisionista vuelve a previsualizar antes de firmarla; el origen `REVISION` no consume mandato. El rechazo exige justificación de 3 a 300 caracteres. Las revisiones pasan de `PENDIENTE` a `FIRMADA`, `RECHAZADA`, `EXPIRADA` o `CANCELADA`. Los vencimientos se aplican al consultar o actuar sobre los registros.

### Perfiles, chat y comisiones

Cada cambio del perfil de inversión crea una versión nueva, independiente de la asociación. Valida nivel de riesgo, horizonte, entre 1 y 5 objetivos y tolerancia de pérdida entera entre 0 y 100. La consulta devuelve hasta 50 versiones.

El chat persiste mensajes de 1 a 2.000 caracteres. GET admite `desde` y retorna hasta 200 mensajes; marca como leídos los mensajes recibidos de la contraparte. Redis entrega avisos a ambos usuarios tras guardar el mensaje. El historial HTTP permite recuperar mensajes aunque no haya entrega en vivo.

El resumen de comisiones consulta ms06 por lotes de 100 órdenes, agrupa por cliente y mes y distingue importes liquidados y por liquidar. Considera hasta 1.000 órdenes firmadas y comunica si el resultado alcanzó ese límite. ms12 informa el reparto recibido; no realiza la liquidación contable.

| Tabla | Contenido |
|---|---|
| `perfil_comisionista` | Presentación profesional y admisión de clientes |
| `asociacion` | Participantes, mandato, consumo y terminación |
| `plan`, `item_plan` | Propuesta, estado y órdenes estimadas |
| `orden_firmada` | Identificador para ms04, origen y firma temporal |
| `solicitud_revision` | Orden del cliente y respuesta del comisionista |
| `perfil_inversion` | Versiones de riesgo y objetivos |
| `mensaje` | Texto, autor y lectura |
| `bitacora` | Actor, acción, detalles y fecha; adición por convención de aplicación |
| `outbox` | Sobre del evento y fecha de publicación |

Las relaciones críticas usan protección frente al borrado; existen índices por asociación/estado y restricciones de versión única del perfil. Los importes se almacenan en campos decimales. Definición: [models.py](asesoria/models.py).

## 5. Comunicación e integraciones

inf01 publica `/api/comisionistas/*` y `/api/asesoria/*`, elimina el prefijo `/api` y entrega identidad y roles. Las rutas siguientes corresponden al servicio; no se añade barra final automáticamente.

| Método | Ruta | Acceso / función |
|---|---|---|
| GET | `/comisionistas` | Usuario autenticado; catálogo |
| GET | `/comisionistas/{id}` | Usuario autenticado; detalle |
| GET, PUT | `/comisionistas/me/perfil` | Comisionista; perfil propio |
| GET, PATCH, DELETE | `/asesoria/asociacion` | Inversionista; consulta, monto y terminación |
| POST | `/asesoria/asociaciones` | Inversionista; elegir comisionista |
| GET | `/asesoria/clientes`, `/asesoria/clientes/{id}` | Comisionista; clientes vigentes |
| POST | `/asesoria/clientes/{id}/ordenes` | Comisionista; operar bajo mandato o generar plan |
| POST | `/asesoria/clientes/{id}/planes` | Comisionista; propuesta |
| GET | `/asesoria/planes` | Participante; planes visibles |
| POST | `/asesoria/planes/{id}/aprobar`, `/rechazar` | Inversionista; responder plan |
| POST | `/asesoria/planes/{id}/retirar` | Comisionista; retirar plan |
| GET | `/asesoria/ordenes`, `/asesoria/bitacora` | Participante; historial visible |
| GET, POST | `/asesoria/solicitudes` | Listar; creación exclusiva del inversionista |
| POST | `/asesoria/solicitudes/{id}/firmar`, `/rechazar` | Comisionista; revisión |
| POST | `/asesoria/solicitudes/{id}/cancelar` | Inversionista; cancelar revisión |
| GET, PUT | `/asesoria/perfil-inversion` | Inversionista; versiones propias |
| GET | `/asesoria/clientes/{id}/perfil-inversion` | Comisionista; perfil del cliente vigente |
| GET | `/asesoria/comisiones` | Comisionista; filtros `desde`, `hasta` |
| GET, POST | `/asesoria/chat` | Inversionista; conversación vigente |
| GET, POST | `/asesoria/clientes/{id}/chat` | Comisionista; conversación con cliente |
| GET | `/interno/asociaciones/vigente` | Backend; `comisionistaId`, `clienteId` |
| GET | `/salud` | Estado del proceso |
| GET | `/docs/`, `/docs/openapi.json` | Swagger UI y especificación |

Las terminaciones `/rechazar` de la tabla representan la ruta completa con el mismo prefijo e identificador. Rutas exactas: [urls de asesoría](asesoria/urls.py), [urls generales](config/urls.py) y [OpenAPI](docs/endpoints/openapi.yaml).

| Dependencia | Llamadas / finalidad |
|---|---|
| ms01 | `/interno/comisionistas`, detalle por ID, contacto y avatar de usuarios |
| ms04 | `POST /interno/ordenes/previsualizar`, `GET /interno/ordenes?ids=...` |
| ms06 | `GET /interno/comisiones/ordenes?ids=...` |
| RabbitMQ | Publicación en `acciones.eventos`, vhost `/critico`, routing key igual al tipo |
| Redis / ms13 | Canales `usuario.{id}`; sobres `chat.mensaje`, `asesoria.revision`, `asesoria.perfilInversion` |

Eventos de negocio emitidos por las reglas: `AsociacionCreada`, `AsociacionTerminada`, `MandatoActualizado`, `PlanCreado`, `PlanAprobado`, `PlanRechazado`, `OrdenFirmada`, `RevisionSolicitada`, `RevisionRechazada` y `PerfilInversionActualizado`. El sobre plano contiene `eventId`, `tipo`, `version=1`, `ocurridoEn`, `productor=ms12` y datos específicos. ms04 recibe `OrdenFirmada`; la infraestructura replica eventos hacia soporte para notificaciones y auditoría.

La entrada de revisiones se realiza por HTTP. Los procesos del repositorio publican eventos RabbitMQ; no implementan un consumidor de `OrdenCreada`. Redis transporta avisos efímeros; la persistencia del chat permanece en la base de ms12.

## 6. Seguridad y tolerancia a fallos

- El decorador valida UUID de `X-Usuario-Id`, roles de `X-Usuario-Roles`, método HTTP y cuerpo JSON. La validación JWT está delegada a inf01; el backend debe impedir encabezados de identidad provenientes de accesos directos no confiables.
- La autorización por objeto filtra asociaciones del usuario. Un comisionista accede a clientes vigentes propios; un recurso ajeno devuelve 404. Las rutas internas dependen del aislamiento de red y no usan JWT local.
- La API no usa sesiones ni cookies propias; las vistas autenticadas están exentas de CSRF. `SecurityMiddleware` y `ALLOWED_HOSTS` forman parte de la configuración Django.
- Las órdenes validan ticker, lado, tipo y cantidades enteras entre 1 y 100.000; ms04 valida disponibilidad y reglas de mercado. Las solicitudes repetidas sobre estados ya respondidos producen conflicto.
- `transaction.atomic`, `select_for_update`, restricciones únicas y comprobaciones de estado protegen cambios locales. Un conflicto de versión del perfil se devuelve como 409.
- Outbox usa mensajes persistentes, `mandatory`, publisher confirms y bloqueo `skip_locked`; marca publicación tras confirmación. El proceso reconecta cada 5 s ante errores AMQP o de base de datos. La entrega es al menos una vez: consumidores deduplican por `eventId`.
- HTTP tiene timeout configurable. Operaciones críticas devuelven 503 ante indisponibilidad de servicios. Nombre/avatar, estados y comisiones tienen degradación selectiva: pueden presentarse sin información externa.
- Un error Redis registra advertencia y conserva el dato persistido. Sus avisos no tienen la garantía durable del outbox.

Los errores de aplicación emplean `error`, `mensaje` y, cuando corresponde, `errores`. Códigos principales: 400 por datos, 401 por identidad, 403 por rol, 404 por ausencia o visibilidad, 405 por método, 409 por regla/estado, 422 por orden rechazada y 503 por dependencia no disponible.

## 7. Pruebas, operación y mantenimiento

Instalar herramientas de desarrollo y ejecutar desde la raíz:

```bash
python -m pip install -r requirements-dev.txt
make calidad
make lint
make pruebas
make integracion MS12_URL=http://localhost:8112
```

[Makefile](Makefile) ejecuta compilación sintáctica, Ruff, Pylint y pruebas Django con Coverage. [pyproject.toml](pyproject.toml) exige cobertura mínima de 80 %. La colección Postman requiere el servidor y sus dependencias reales o el simulador incluido en [postman](postman). Las pruebas cubren API, reglas, estados, revisiones y perfiles con integraciones simuladas.

Operación básica:

```bash
python manage.py check
python manage.py showmigrations
python manage.py migrate --noinput
python manage.py publicar_outbox
```

Los logs salen a consola con fecha, nivel y logger; HTTPX y Pika reducen su verbosidad a WARNING. `/salud` devuelve `servicio=ms12` y `estado=ok` sin consultar dependencias. Supervisar web y publicador por separado, errores de integración y cantidad/antigüedad de filas con `publicado_en` nulo.

| Síntoma | Comprobación |
|---|---|
| 401/403 en API | Encabezados sustituidos por inf01, UUID y roles exactos |
| 404 de cliente | Asociación vigente y pertenencia al comisionista |
| 409 al responder plan/revisión | Estado actual, vencimiento y vigencia de asociación |
| 503 al operar | URL, red y respuesta de ms01/ms04; timeout configurado |
| Orden firmada sin aparecer todavía en ms04 | Outbox, publicador, enlaces RabbitMQ y consumidor de ms04 |
| Chat visible por HTTP sin aviso en vivo | URL Redis, canales y conexión WebSocket de ms13 |
| Datos de comisión ausentes | Disponibilidad de ms06 y existencia de ejecución liquidada |
| Error de host o migración al arrancar | `DJANGO_ALLOWED_HOSTS`, `DATABASE_URL` y bandera `MS12_MIGRAR` |

Respaldar PostgreSQL antes de modificar el esquema. Conservar órdenes, asociaciones, bitácora y eventos para correlación entre servicios. Revisar cambios de contrato con ms01, ms04, ms06 y ms13; usar las migraciones del repositorio y evitar ediciones manuales que alteren estados o importes sin trazabilidad.

