"""Patrón State para el ciclo de vida de la propuesta (``Plan``) — escenario 6.

Problema que resuelve (ver ``Documentation/patrones-diseno-propuestas.md``, ms12 · State):
la propuesta tiene un ciclo de vida con transiciones válidas que dependen del **actor**
(el comisionista propone y retira; el cliente aprueba o rechaza; el sistema la hace vencer;
terminar la asociación la cancela). Antes, esa lógica vivía dispersa en ``reglas.py`` como
``if estado != PENDIENTE`` repartidos. El patrón State la reúne: cada estado es un objeto
que sabe qué transiciones admite, de modo que un plan nunca queda en un estado imposible.

Diseño (POO plena en Python, como indica el documento para ms12):

- ``EstadoPlan``: clase base abstracta. Cada operación (``aprobar``, ``rechazar``,
  ``retirar``, ``cancelar``, ``vencer``) por omisión rechaza la transición. Solo el estado
  que la admite la sobreescribe.
- Estados concretos: ``Pendiente`` (el único con transiciones salientes) y los terminales
  ``Aprobado``, ``Rechazado``, ``Expirado`` y ``Cancelado``.
- *Context*: el propio modelo ``Plan`` (ver ``models.py``), que resuelve su estado con
  ``Plan.estado_patron`` y delega las transiciones en él. El efecto de cada transición
  (firmar órdenes, sellar fecha, bitácora, eventos) se inyecta como ``accion`` para no
  acoplar la máquina de estados a la persistencia ni a la mensajería.

Los códigos y textos son los mismos que ya devolvía ``reglas._exigir_pendiente``, así que
los contratos HTTP (``PLAN_RESPONDIDO``, ``SIN_ASOCIACION``) no cambian.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - solo para anotaciones de tipo
    from .models import Plan


class TransicionInvalida(Exception):
    """Se intentó una transición que el estado actual no admite.

    ``reglas.py`` la traduce al mismo ``ReglaAsesoria`` que antes (código ``PLAN_RESPONDIDO``
    o ``SIN_ASOCIACION``), de modo que la vista responde con el HTTP de siempre.
    """

    def __init__(self, codigo: str, mensaje: str):
        super().__init__(mensaje)
        self.codigo = codigo


# Acción opcional que ejecuta el efecto de la transición dentro de la transacción del
# servicio (firmar las órdenes del plan, sellar fechas, escribir bitácora, emitir eventos).
# Alias en texto: ``Plan`` solo existe bajo TYPE_CHECKING, así que no se resuelve en runtime.
Accion = Callable[["Plan"], None]


class EstadoPlan:
    """Estado abstracto. Por omisión toda transición es inválida; cada estado concreto
    habilita solo las suyas. ``codigo`` coincide con ``Plan.Estado`` para ir y volver del
    valor persistido en la columna ``estado``."""

    codigo: str

    # --- transiciones; las concretas sobreescriben las que admiten -------------------

    def aprobar(self, plan: Plan, accion: Accion | None = None) -> None:
        del accion  # las transiciones comparten firma; el estado base no aplica el efecto
        self._rechazar(plan)

    def rechazar(self, plan: Plan, accion: Accion | None = None) -> None:
        del accion
        self._rechazar(plan)

    def retirar(self, plan: Plan, accion: Accion | None = None) -> None:
        del accion
        self._rechazar(plan)

    def cancelar(self, plan: Plan, accion: Accion | None = None) -> None:
        del accion
        self._rechazar(plan)

    def vencer(self, plan: Plan, accion: Accion | None = None) -> None:
        # Vencer un plan que ya no está pendiente no es un error: simplemente no hace nada
        # (así ``vencer_planes`` puede barrer en lote sin cuidar el estado de cada uno).
        del plan, accion

    # --- utilidades compartidas ------------------------------------------------------

    def _rechazar(self, plan: Plan) -> None:
        raise TransicionInvalida('PLAN_RESPONDIDO', f'El plan ya está {plan.get_estado_display().lower()}')

    def _transicionar(self, plan: Plan, destino: EstadoPlan, accion: Accion | None) -> None:
        """Deja el plan en el estado destino y ejecuta el efecto (si lo hay).

        El estado se fija **antes** del efecto para que, cuando ``accion`` persista el plan,
        ya guarde el estado nuevo (la columna ``estado`` entra en el ``update_fields``)."""
        plan.estado = destino.codigo
        if accion is not None:
            accion(plan)

    def es_final(self) -> bool:
        return self.codigo != Pendiente.codigo


class Pendiente(EstadoPlan):
    """Esperando la respuesta del cliente. Único estado con transiciones salientes."""

    codigo = 'PENDIENTE'

    def aprobar(self, plan: Plan, accion: Accion | None = None) -> None:
        self._transicionar(plan, _APROBADO, accion)

    def rechazar(self, plan: Plan, accion: Accion | None = None) -> None:
        self._transicionar(plan, _RECHAZADO, accion)

    def retirar(self, plan: Plan, accion: Accion | None = None) -> None:
        self._transicionar(plan, _CANCELADO, accion)

    def cancelar(self, plan: Plan, accion: Accion | None = None) -> None:
        self._transicionar(plan, _CANCELADO, accion)

    def vencer(self, plan: Plan, accion: Accion | None = None) -> None:
        self._transicionar(plan, _EXPIRADO, accion)


class Aprobado(EstadoPlan):
    """Terminal: el cliente aprobó y cada ítem se firmó como orden."""

    codigo = 'APROBADO'


class Rechazado(EstadoPlan):
    """Terminal: el cliente rechazó la propuesta."""

    codigo = 'RECHAZADO'


class Expirado(EstadoPlan):
    """Terminal: venció sin respuesta a tiempo."""

    codigo = 'EXPIRADO'


class Cancelado(EstadoPlan):
    """Terminal: lo retiró el comisionista o se canceló al terminar la asociación."""

    codigo = 'CANCELADO'


# Instancias compartidas (los estados no guardan datos: el dato vive en el ``Plan``).
_PENDIENTE = Pendiente()
_APROBADO = Aprobado()
_RECHAZADO = Rechazado()
_EXPIRADO = Expirado()
_CANCELADO = Cancelado()

POR_CODIGO: dict[str, EstadoPlan] = {
    e.codigo: e for e in (_PENDIENTE, _APROBADO, _RECHAZADO, _EXPIRADO, _CANCELADO)
}


def estado_de(codigo: str) -> EstadoPlan:
    """Devuelve el objeto estado para el valor guardado en ``Plan.estado``."""
    return POR_CODIGO[codigo]
