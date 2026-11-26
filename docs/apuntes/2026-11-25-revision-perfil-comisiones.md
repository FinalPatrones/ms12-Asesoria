# 25-nov · Revisión de órdenes del cliente, perfil de inversión y comisiones

Pantallas del inventario que mostraban el marcador "Pantalla pendiente" (UI-COM-03, UI-COM-06 y
UI-INV-24) y necesitaban backend en ms12.

## Decisiones

- **Revisión (HU-62, CU-19).** El cliente arma la orden en Operar y elige "Enviar a revisión de mi
  comisionista". La solicitud vive solo en ms12 (`SolicitudRevision`, PENDIENTE) y **no se crea en
  ms04 ni reserva saldo** hasta que el comisionista la firma. Así se cumple "rechazar libera las
  reservas" sin compensación y no se toca la saga de ms04.
- Al firmar se previsualiza otra vez (el precio o el saldo pudieron cambiar) y sale el mismo
  `OrdenFirmada` del mandato con `origen: REVISION` y `solicitudId`; ms04 ya acepta cualquier origen.
  **No consume el monto de libre manejo**: la orden la decidió el cliente.
- El rechazo exige justificación (3 a 300 caracteres). Sin respuesta en 24 h
  (`MS12_SOLICITUD_VIGENCIA_HORAS`) vence al leerla, como los planes. Terminar la asociación cancela
  las pendientes.
- La revisión es **opcional** (el cliente con comisionista también puede operar solo). HU-62 CA1
  dice que "queda pendiente de revisión"; hacerla obligatoria exige tocar ms04. Queda en el backlog
  para decidirlo con el cliente.
- **Perfil de inversión (HU-65, CU-30).** Va en ms12 y no en ms01: es información para la asesoría.
  Es del inversionista (no de la asociación), así lo conserva si cambia de comisionista. Cada `PUT`
  crea una versión nueva (`unique(inversionista_id, version)`); dos guardados simultáneos → 409
  `CONFLICTO`.
- El evento `PerfilInversionActualizado` lleva `versionPerfil` y no `version`: `version` es un campo
  del sobre (`sobre.CAMPOS_SOBRE`) y se descartaba.
- **Comisiones (HU-56, UI-COM-06).** `GET /asesoria/comisiones` usa las órdenes firmadas de ms12 y
  la comisión cobrada por ms06 (`/interno/comisiones/ordenes`, en lotes de 100 ids). La liquidación
  por periodo (HU-66) no existe: todo lo cobrado sale como `POR_LIQUIDAR`.
- **Avisos en vivo.** `tiempo_real.publicar(usuario, tipo, datos)` publica `asesoria.revision` y
  `asesoria.perfilInversion` en `usuario.{id}` de db04 después del commit. ms13 reenvía cualquier
  mensaje de esos canales (`hub.repartir`), así que no requiere cambios.

## Verificación

- `make calidad`: compileall, Ruff sin hallazgos, Pylint 10.00/10, 49 pruebas, cobertura 95 %
  (`vistas.py` 99 %, `reglas.py` 97 %, `models.py` y `tiempo_real.py` 100 %).
- Postman con `postman/simulador.py` (ms01 y ms04 simulados; el simulador no responde `/interno/comisiones`, así que ms06 queda "sin respuesta" y las comisiones salen `SIN_COBRO`) y SQLite: 40 peticiones,
  43 aserciones, 0 fallos.
