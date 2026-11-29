# 2026-11-28 · Estado de liquidación de las comisiones (HU-66)

## Qué cambia
- `/asesoria/comisiones`: cada orden dice `SIN_COBRO`, `POR_LIQUIDAR`, `PARCIAL` o `LIQUIDADA`. `total.liquidado` deja de ser `0.00` fijo y `total.porLiquidar` es lo cobrado menos lo pagado.
- `comision` (en `/asesoria/comisiones` y `/asesoria/ordenes`) agrega `parteLiquidada` y `liquidacionId`.

## Decisiones
- **El dato viene de ms06** (`/interno/comisiones/ordenes`, que ya se consultaba), no de un evento: ms06 es el dueño del pago y así no hay réplica que se desincronice.
- **`PARCIAL`**: una orden con varias ejecuciones puede quedar repartida en dos pagos (el administrador cerró el periodo entre una ejecución y otra).
- **Compatibilidad**: si ms06 aún no manda los campos nuevos, `parteLiquidada` vale 0 y la orden queda `POR_LIQUIDAR`, como antes.

## Verificación
`make calidad`: compileall, Ruff, Pylint 10/10, 50 pruebas (una nueva), cobertura 95 %.
