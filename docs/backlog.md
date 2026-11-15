# Backlog — ms12 Asesoría

## Hecho

- [x] 15-nov · `avatar` del comisionista y `clienteAvatar` del cliente en las respuestas (de ms01): el catálogo, la cartera, la ficha y el chat muestran la foto subida.
- [x] 15-nov · **Escenario 6 (AUD-190, AUD-224):** catálogo de comisionistas con perfil público, asociación con monto de libre manejo, órdenes del comisionista (firmadas dentro del monto o como plan si lo exceden), planes con aprobación de un clic, rechazo, retiro y vencimiento, chat de la asociación, bitácora, autorización por objeto, `OrdenFirmada` para ms04 (AUD-214) por outbox y `publicar_outbox`. PostgreSQL (bd_asesoria), Makefile, Ruff + Pylint, cobertura 93 %, Postman con simulador de ms01/ms04. Rama `feat/ms12/asesoria/escenario-6`. Apunte `2026-11-15-escenario-6.md`.

## Pendiente

- [ ] Revisión de órdenes que crea el propio cliente (CU-19, RF-31): hoy el cliente con comisionista opera solo, sin pasar por revisión.
- [ ] Reporte mensual al cliente con ganancias y comisiones (escenario 6) en ms10.
- [ ] Avisos de plan nuevo y mensaje nuevo por ms08 (hoy ms08 ignora los eventos de ms12).
- [ ] Chat por WebSocket: publicar cada mensaje nuevo en db04 (`usuario.{id}` del destinatario, `MensajeAsesoria`) para que ms13 lo entregue por `/ws`; hoy el frontend consulta cada 5 s. Ver `ProyectoFinal/backlog.md` (Eventos e interoperabilidad).
