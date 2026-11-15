# Calidad de ms12 en local. Lo mismo corre en GitHub Actions en los PR hacia
# main (.github/workflows/calidad.yml).
#   make calidad       compileall + Ruff + Pylint + pruebas con cobertura >= 80 %
#   make lint          solo compilación y linters (Ruff + Pylint)
#   make pruebas       pruebas con cobertura (SQLite; ms01 y ms04 simulados)
#   make integracion   colección Postman contra ms12 en ejecución (MS12_URL)

PY ?= python
MS12_URL ?= http://localhost:8112

.PHONY: calidad lint compile ruff pylint pruebas integracion

calidad: lint pruebas

lint: compile ruff pylint

compile:
	$(PY) -m compileall -q config asesoria

ruff:
	$(PY) -m ruff check .

pylint:
	$(PY) -m pylint config asesoria --ignore=tests,migrations

pruebas:
	$(PY) -m coverage run manage.py test
	$(PY) -m coverage report

integracion:
	npx -y newman run postman/ms12-asesoria.postman_collection.json --env-var baseUrl=$(MS12_URL)
