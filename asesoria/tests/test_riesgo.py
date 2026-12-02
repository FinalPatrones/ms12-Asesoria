"""Modelo ponderado del perfil de riesgo: 60 % ingresos (en salarios mínimos), 40 % dependientes."""
from decimal import Decimal

from django.test import SimpleTestCase, override_settings

from asesoria.servicios import riesgo

SALARIO = Decimal('500')


class RiesgoTests(SimpleTestCase):
    def test_umbrales_de_ingresos(self):
        casos = {'1999.99': riesgo.BAJO, '2000': riesgo.MEDIO, '5000': riesgo.MEDIO, '5000.01': riesgo.ALTO}
        for ingreso, nivel in casos.items():
            salarios = riesgo.en_salarios_minimos(Decimal(ingreso), SALARIO)
            self.assertEqual(riesgo.nivel_ingresos(salarios), nivel, ingreso)
        # Se muestra redondeado, pero 3,99998 salarios sigue siendo Bajo.
        e = riesgo.evaluar(Decimal('1999.99'), 0, SALARIO)
        self.assertEqual((str(e['salarios_minimos']), e['nivel_ingresos']), ('4.00', riesgo.BAJO))

    def test_umbrales_de_dependientes(self):
        esperado = {0: riesgo.ALTO, 1: riesgo.MEDIO, 2: riesgo.MEDIO, 3: riesgo.BAJO, 7: riesgo.BAJO}
        for dependientes, nivel in esperado.items():
            self.assertEqual(riesgo.nivel_dependientes(dependientes), nivel, dependientes)

    def test_las_nueve_combinaciones(self):
        ingresos = {riesgo.BAJO: Decimal('1000'), riesgo.MEDIO: Decimal('3000'), riesgo.ALTO: Decimal('9000')}
        dependientes = {riesgo.BAJO: 4, riesgo.MEDIO: 1, riesgo.ALTO: 0}
        # (ingresos, dependientes) → (puntaje, nivel)
        esperado = {
            (1, 1): ('1.00', 'CONSERVADOR'), (1, 2): ('1.40', 'CONSERVADOR'), (1, 3): ('1.80', 'MODERADO'),
            (2, 1): ('1.60', 'MODERADO'), (2, 2): ('2.00', 'MODERADO'), (2, 3): ('2.40', 'MODERADO'),
            (3, 1): ('2.20', 'MODERADO'), (3, 2): ('2.60', 'AGRESIVO'), (3, 3): ('3.00', 'AGRESIVO'),
        }
        for (i, d), (puntaje, nivel) in esperado.items():
            e = riesgo.evaluar(ingresos[i], dependientes[d], SALARIO)
            self.assertEqual((e['nivel_ingresos'], e['nivel_dependientes']), (i, d))
            self.assertEqual((str(e['puntaje']), e['nivel_riesgo']), (puntaje, nivel), (i, d))

    @override_settings(SALARIO_MINIMO_USD='600.00')
    def test_salario_de_referencia_configurable(self):
        self.assertEqual(riesgo.salario_minimo_usd(), Decimal('600.00'))
        e = riesgo.evaluar(Decimal('2400'), 0)
        self.assertEqual((str(e['salarios_minimos']), e['nivel_ingresos']), ('4.00', riesgo.MEDIO))
