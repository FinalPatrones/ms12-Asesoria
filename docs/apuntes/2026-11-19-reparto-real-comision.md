# Reparto real de la comisión en las órdenes firmadas

19-nov-2026 · rama `feat/ms12/asesoria/reparto-real-comision`

`GET /asesoria/ordenes` agrega `comision { base, porcentaje, total, parteAccionesUd, parteComisionista }` de cada orden firmada, consultada a ms06 (`GET /interno/comisiones/ordenes`, FinalPatrones/ms06-PortafolioFondos#8). Es `null` mientras la orden no se liquide o si ms06 no responde (la lista sigue saliendo). El frontend lo usa en "Para usted / Para el cliente" y solo estima con 2 % y 40/60 cuando viene `null`.

Configuración: `MS06_URL` (en la VPS, `http://ms06:8080` en el compose de inf04, rama `feat/inf04/ms12/url-ms06`).

Verificación: `make calidad` (Ruff, Pylint 10/10, pruebas, cobertura 93 %).
