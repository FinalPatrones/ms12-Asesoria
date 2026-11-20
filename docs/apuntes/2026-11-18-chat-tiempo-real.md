# Chat comisionista–inversionista en tiempo real

18-nov-2026 · rama `feat/ms12/asesoria/chat-tiempo-real`

## Qué se pidió

En la revisión del frontend se pidió que el chat entre el comisionista y el inversionista vaya por WebSocket y no por consultas periódicas (el frontend pedía `GET …/chat?desde=` cada 5 s).

## Decisión

- ms12 no abre WebSockets: el único gateway de tiempo real es ms13 (`/ws`). ms13 ya reenvía tal cual todo lo que llega al canal `usuario.{id}` de db04, igual que hace con los avisos de ms08. Por eso **ms13 no cambia**.
- Al guardar un mensaje, ms12 lo publica (con `transaction.on_commit`) en `usuario.{inversionista}` y `usuario.{comisionista}` como `{ tipo: "chat.mensaje", datos }`. Se publica también al autor para que sus otras pestañas lo vean.
- Es un dato efímero, no un evento de negocio: no va al outbox ni a RabbitMQ (regla del proyecto: datos efímeros por Redis). El historial sigue en la base de ms12.
- Si `REDIS_CACHE_URL` no está o db04 falla, el mensaje se guarda igual (201) y queda un `WARNING` en el log; el frontend lo trae al abrir la conversación o con su consulta de respaldo (cada 15 s).

## Dependencias

- inf05: `ms12` en `redis_cache_clientes` (rama `feat/inf05/bases-datos/ms12-redis-cache`) para que `ms12.datos.env` traiga `REDIS_CACHE_URL`.
- Frontend: rama `feat/frontend/interfaz/revision-usuario-accionista-comisionista` escucha `chat.mensaje`.
- Nueva dependencia: `redis` (cliente de Python).

## Verificación

`make calidad`: compileall, Ruff, Pylint 10/10, 26 pruebas, cobertura 93 % (`tiempo_real.py` 100 %).
