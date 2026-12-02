"""Perfilamiento de riesgo del inversionista: modelo ponderado de dos factores (02-dic).

- **Ingresos mensuales (60 %)**, expresados en salarios mínimos de Colombia en USD
  (``settings.SALARIO_MINIMO_USD``) para que los umbrales sigan vigentes frente a la
  inflación y el tipo de cambio: menos de 4 → Bajo; de 4 a 10 → Medio; más de 10 → Alto.
- **Dependientes económicos (40 %)**: 3 o más → Bajo; 1 o 2 → Medio; ninguno → Alto
  (cuantas más obligaciones, menos dinero puede arriesgar sin afectar a otras personas).

Cada factor vale 1 (Bajo), 2 (Medio) o 3 (Alto); el puntaje es 0,6 × ingresos + 0,4 ×
dependientes y el nivel es el más cercano (< 1,5 Bajo; 1,5 a 2,5 Medio; > 2,5 Alto). Ninguna
combinación cae justo en 1,5 o 2,5.

El nivel se guarda con los códigos de siempre (``CONSERVADOR`` = Bajo, ``MODERADO`` = Medio,
``AGRESIVO`` = Alto) para no romper el historial ni los eventos.
"""

from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings

BAJO, MEDIO, ALTO = 1, 2, 3
PESO_INGRESOS, PESO_DEPENDIENTES = Decimal('0.6'), Decimal('0.4')
NOMBRES = {BAJO: 'BAJO', MEDIO: 'MEDIO', ALTO: 'ALTO'}
CODIGO_RIESGO = {BAJO: 'CONSERVADOR', MEDIO: 'MODERADO', ALTO: 'AGRESIVO'}


def salario_minimo_usd() -> Decimal:
    return Decimal(str(settings.SALARIO_MINIMO_USD)).quantize(Decimal('0.01'))


def en_salarios_minimos(ingreso_usd: Decimal, salario: Decimal | None = None) -> Decimal:
    """Ingreso en salarios mínimos, sin redondear (los umbrales se comparan con el valor exacto)."""
    return Decimal(ingreso_usd) / (salario or salario_minimo_usd())


def nivel_ingresos(salarios: Decimal) -> int:
    if salarios < 4:
        return BAJO
    return MEDIO if salarios <= 10 else ALTO


def nivel_dependientes(dependientes: int) -> int:
    if dependientes >= 3:
        return BAJO
    return MEDIO if dependientes >= 1 else ALTO


def evaluar(ingreso_usd: Decimal, dependientes: int, salario: Decimal | None = None) -> dict:
    """Factores, puntaje y nivel de riesgo con el salario mínimo de referencia (o el dado)."""
    salario = salario or salario_minimo_usd()
    salarios = en_salarios_minimos(ingreso_usd, salario)
    ingresos, deps = nivel_ingresos(salarios), nivel_dependientes(dependientes)
    puntaje = (PESO_INGRESOS * ingresos + PESO_DEPENDIENTES * deps).quantize(Decimal('0.01'))
    nivel = BAJO if puntaje < Decimal('1.5') else MEDIO if puntaje <= Decimal('2.5') else ALTO
    return {
        'salario_minimo_usd': salario,
        'salarios_minimos': salarios.quantize(Decimal('0.01'), ROUND_HALF_UP),
        'nivel_ingresos': ingresos,
        'nivel_dependientes': deps,
        'puntaje': puntaje,
        'nivel': nivel,
        'nivel_riesgo': CODIGO_RIESGO[nivel],
    }
