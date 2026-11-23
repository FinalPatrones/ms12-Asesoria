# Backlog — ms12 Asesoría

## Hecho

- [x] 22-nov · **Patrón State del ciclo de vida de la propuesta (`Plan`).** La lógica de transiciones (PENDIENTE → APROBADO/RECHAZADO/EXPIRADO/CANCELADO) pasa de `if estado != PENDIENTE` dispersos a `asesoria/estados.py`: una clase por estado con sus transiciones válidas (`aprobar`, `rechazar`, `retirar`, `cancelar`, `vencer`) y el `Plan` como *Context* que delega. El efecto de cada transición (firmar órdenes, bitácora, eventos) se inyecta como callback, así que endpoints, eventos y respuestas no cambian. Sin migración (el modelo es el mismo). `estados.py` y `models.py` al 100 % de cobertura; 31 pruebas, Ruff y Pylint 10/10, cobertura 94 %. Verificación funcional de solo lectura contra la VPS (`/salud` 200, rutas de planes activas). Rama `feat/ms12/asesoria/patron-state`. (patrones-diseno-propuestas.md, ms12 · State.)

- [x] 19-nov · `GET /asesoria/ordenes` con la comisión real de ms06 (`comision`). Rama `feat/ms12/asesoria/reparto-real-comision`.

- [x] 15-nov · `avatar` del comisionista y `clienteAvatar` del cliente en las respuestas (de ms01): el catálogo, la cartera, la ficha y el chat muestran la foto subida.
- [x] 15-nov · **Escenario 6 (AUD-190, AUD-224):** catálogo de comisionistas con perfil público, asociación con monto de libre manejo, órdenes del comisionista (firmadas dentro del monto o como plan si lo exceden), planes con aprobación de un clic, rechazo, retiro y vencimiento, chat de la asociación, bitácora, autorización por objeto, `OrdenFirmada` para ms04 (AUD-214) por outbox y `publicar_outbox`. PostgreSQL (bd_asesoria), Makefile, Ruff + Pylint, cobertura 93 %, Postman con simulador de ms01/ms04. Rama `feat/ms12/asesoria/escenario-6`. Apunte `2026-11-15-escenario-6.md`.

- [x] 18-nov · **Chat en vivo:** cada mensaje se publica en `usuario.{id}` de db04 (inversionista y comisionista) como `chat.mensaje` y ms13 lo entrega por `/ws`; el frontend deja de consultar cada 5 s. Requiere `REDIS_CACHE_URL` (inf05, rama `feat/inf05/bases-datos/ms12-redis-cache`). Rama `feat/ms12/asesoria/chat-tiempo-real`. Apunte `2026-11-18-chat-tiempo-real.md`.

## Pendiente

- [ ] Revisión de órdenes que crea el propio cliente (CU-19, RF-31): hoy el cliente con comisionista opera solo, sin pasar por revisión.
- [ ] Reporte mensual al cliente con ganancias y comisiones (escenario 6) en ms10.
- [ ] Avisos de plan nuevo y mensaje nuevo por ms08 (hoy ms08 ignora los eventos de ms12).
