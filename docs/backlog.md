# Backlog — ms12 Asesoría

## Hecho

- [x] 02-dic · **Perfilamiento de riesgo ponderado (HU-65, UI-INV-24, UI-COM).** El nivel de riesgo deja de elegirlo el cliente: ms12 lo calcula con ingresos mensuales en USD convertidos a salarios mínimos de Colombia (60 %; < 4 Bajo, 4–10 Medio, > 10 Alto) y dependientes económicos (40 %; ≥ 3 Bajo, 1–2 Medio, 0 Alto), redondeando el puntaje ponderado al nivel más cercano (`asesoria/servicios/riesgo.py`). Bajo/Medio/Alto se guardan como `CONSERVADOR`/`MODERADO`/`AGRESIVO` para no romper historial ni eventos. Salario de referencia `MS12_SALARIO_MINIMO_USD` (560.10: SMMLV 2026 $1.750.905 COP, Decreto 0159 de 2026, / TRM $3.126,08); cada versión guarda el salario y el puntaje con que se calculó. El comisionista vigente confirma los dependientes (`POST /asesoria/clientes/{id}/perfil-inversion/confirmar-dependientes`, bitácora `DEPENDIENTES_CONFIRMADOS`, aviso en vivo al cliente); se conserva en versiones nuevas si el dato no cambia. Migración `0003` (solo columnas nulas: los perfiles previos conservan su nivel). Ingresos y dependientes se capturan en el perfil, no en el registro (ms01 no cambia). Ruff + Pylint 10/10, 56 pruebas.
- [ ] Actualizar `MS12_SALARIO_MINIMO_USD` cada año con el nuevo SMMLV y una TRM de referencia.

- [x] 25-nov · **Revisión de órdenes del cliente (HU-62, CU-19, UI-COM-03), perfil de inversión (HU-65, CU-30, UI-INV-24) y comisiones del comisionista (HU-56, UI-COM-06).** Modelos `SolicitudRevision` y `PerfilInversion` (migración `0002`), origen `REVISION` en `OrdenFirmada`, endpoints `/asesoria/solicitudes[/{id}/firmar|rechazar|cancelar]`, `/asesoria/perfil-inversion`, `/asesoria/clientes/{id}/perfil-inversion` y `/asesoria/comisiones`, eventos `RevisionSolicitada`, `RevisionRechazada` y `PerfilInversionActualizado`, avisos en vivo `asesoria.revision` y `asesoria.perfilInversion`. 49 pruebas, cobertura 95 %, Postman 40 peticiones y 43 aserciones. Rama `feat/ms12/asesoria/revision-y-perfil-inversion`. Apunte `2026-11-25-revision-perfil-comisiones.md`.

- [x] 22-nov · **Patrón State del ciclo de vida de la propuesta (`Plan`).** La lógica de transiciones (PENDIENTE → APROBADO/RECHAZADO/EXPIRADO/CANCELADO) pasa de `if estado != PENDIENTE` dispersos a `asesoria/estados.py`: una clase por estado con sus transiciones válidas (`aprobar`, `rechazar`, `retirar`, `cancelar`, `vencer`) y el `Plan` como *Context* que delega. El efecto de cada transición (firmar órdenes, bitácora, eventos) se inyecta como callback, así que endpoints, eventos y respuestas no cambian. Sin migración (el modelo es el mismo). `estados.py` y `models.py` al 100 % de cobertura; 31 pruebas, Ruff y Pylint 10/10, cobertura 94 %. Verificación funcional de solo lectura contra la VPS (`/salud` 200, rutas de planes activas). Rama `feat/ms12/asesoria/patron-state`. (patrones-diseno-propuestas.md, ms12 · State.)

- [x] 19-nov · `GET /asesoria/ordenes` con la comisión real de ms06 (`comision`). Rama `feat/ms12/asesoria/reparto-real-comision`.

- [x] 15-nov · `avatar` del comisionista y `clienteAvatar` del cliente en las respuestas (de ms01): el catálogo, la cartera, la ficha y el chat muestran la foto subida.
- [x] 15-nov · **Escenario 6 (AUD-190, AUD-224):** catálogo de comisionistas con perfil público, asociación con monto de libre manejo, órdenes del comisionista (firmadas dentro del monto o como plan si lo exceden), planes con aprobación de un clic, rechazo, retiro y vencimiento, chat de la asociación, bitácora, autorización por objeto, `OrdenFirmada` para ms04 (AUD-214) por outbox y `publicar_outbox`. PostgreSQL (bd_asesoria), Makefile, Ruff + Pylint, cobertura 93 %, Postman con simulador de ms01/ms04. Rama `feat/ms12/asesoria/escenario-6`. Apunte `2026-11-15-escenario-6.md`.

- [x] 18-nov · **Chat en vivo:** cada mensaje se publica en `usuario.{id}` de db04 (inversionista y comisionista) como `chat.mensaje` y ms13 lo entrega por `/ws`; el frontend deja de consultar cada 5 s. Requiere `REDIS_CACHE_URL` (inf05, rama `feat/inf05/bases-datos/ms12-redis-cache`). Rama `feat/ms12/asesoria/chat-tiempo-real`. Apunte `2026-11-18-chat-tiempo-real.md`.

## Pendiente

- [x] 28-nov · Estado de liquidación (HU-66): `/asesoria/comisiones` y `/asesoria/ordenes` muestran `LIQUIDADA`, `PARCIAL` o `POR_LIQUIDAR` con `parteLiquidada` y `liquidacionId` de ms06; `total.liquidado` real. Rama `feat/ms12/asesoria/estado-liquidacion-comisiones`. Apunte `2026-11-28-estado-liquidacion-comisiones.md`.
- [ ] ms04: el motivo de la traza de una orden firmada con `origen: REVISION` dice "dentro del monto de libre manejo" (solo distingue PLAN); agregar el texto para REVISION en `FirmasServicio.motivoFirma`.
- [ ] ms08: avisar por correo/WhatsApp la orden enviada a revisión y su respuesta (hoy solo llega en vivo por ms13).
- [ ] Decidir con el cliente si la revisión es obligatoria para todo cliente con comisionista (HU-62 CA1). Hoy es opcional: el cliente elige "Enviar a revisión de mi comisionista" en Operar.
- [ ] Reporte mensual al cliente con ganancias y comisiones (escenario 6) en ms10.
- [ ] Avisos de plan nuevo y mensaje nuevo por ms08 (hoy ms08 ignora los eventos de ms12).
