# 2026-11-15 · La foto de perfil no salía en el escenario 6

**Hallazgo:** el comisionista López subió su foto, pero en el catálogo del inversionista (y en la cartera, la ficha y el chat) salía el ícono de color. Las pantallas nuevas pasaban a `aud-avatar` solo el `usuarioId`; sin `avatar` (`tipo`, `color`, `url`) el componente pinta el ícono derivado del UUID y nunca pide la foto.

**Corrección (tres repos):**
- ms01: `avatar` en `/interno/comisionistas[/{id}]` y `GET /interno/usuarios/{id}/avatar` (404 si el usuario no existe; no crea filas de avatar para ids ajenos).
- ms12: `avatar` en cada comisionista y `clienteAvatar` en los clientes; `null` si ms01 no responde.
- FrontEnd: `[avatar]` en tarjeta, perfil, cartera, ficha, chat (`otro` para la contraparte, `AvatarActual` para uno mismo) y vista previa del perfil público.

La imagen se sigue pidiendo con el JWT de quien mira: ms01 deja ver la del comisionista a cualquiera y la del cliente solo a su comisionista con asociación vigente.

**Verificación:** ms01 `make calidad` (315 pruebas); ms12 Ruff, Pylint 10/10, 22 pruebas, 93 %; FrontEnd typecheck, ESLint, Prettier, build y pruebas que comprueban que con `tipo: FOTO` se pide la imagen y se pinta `<img>`.
