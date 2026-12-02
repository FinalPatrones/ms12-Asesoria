"""Modelo de ms12 · Asesoría (escenario 6) en db01, bd_asesoria (3FN).

- ``PerfilComisionista``: lo que el comisionista cuenta de sí (la identidad y la
  certificación son de ms01).
- ``Asociacion``: el inversionista elige un comisionista y le autoriza un monto de libre
  manejo. Un inversionista tiene a lo sumo una vigente; un comisionista, muchas.
- ``Plan`` e ``ItemPlan``: compras o ventas que el comisionista propone cuando exceden el
  monto autorizado (o cuando prefiere pedir aprobación). El cliente las aprueba o rechaza.
- ``OrdenFirmada``: cada orden que el comisionista firmó para un cliente (``orden_id`` es
  el id de la orden en ms04).
- ``SolicitudRevision``: orden que el cliente envía a su comisionista para que la firme o la
  rechace (HU-62); al firmarse se vuelve una ``OrdenFirmada`` con origen REVISION.
- ``PerfilInversion``: nivel de riesgo y objetivos del cliente, versionado (HU-65).
- ``Mensaje``: chat de la asociación.
- ``Bitacora``: trazabilidad de la relación (append-only por convención; nunca se edita).
- ``EventoOutbox``: eventos por publicar en inf02.
"""
import uuid
from decimal import Decimal

from django.db import models
from django.db.models import Q

from . import estados


class PerfilComisionista(models.Model):
    class Estilo(models.TextChoices):
        CONSERVADOR = 'CONSERVADOR', 'Conservador'
        MODERADO = 'MODERADO', 'Moderado'
        AGRESIVO = 'AGRESIVO', 'Agresivo'

    usuario_id = models.UUIDField(primary_key=True)
    titular = models.CharField(max_length=120, blank=True)
    biografia = models.TextField(max_length=2000, blank=True)
    experiencia_anios = models.PositiveSmallIntegerField(default=0)
    estilo = models.CharField(max_length=12, choices=Estilo.choices, default=Estilo.MODERADO)
    especialidades = models.JSONField(default=list)
    mercados = models.JSONField(default=list)
    idiomas = models.JSONField(default=list)
    acepta_clientes = models.BooleanField(default=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'perfil_comisionista'


class Asociacion(models.Model):
    class Estado(models.TextChoices):
        VIGENTE = 'VIGENTE', 'Vigente'
        TERMINADA = 'TERMINADA', 'Terminada'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    inversionista_id = models.UUIDField()
    comisionista_id = models.UUIDField()
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.VIGENTE)
    # Libre manejo: el comisionista compra sin pedir aprobación mientras no pase de aquí.
    monto_autorizado = models.DecimalField(max_digits=14, decimal_places=2)
    monto_usado = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))
    creada_en = models.DateTimeField(auto_now_add=True)
    terminada_en = models.DateTimeField(null=True, blank=True)
    terminada_por = models.UUIDField(null=True, blank=True)
    motivo_fin = models.CharField(max_length=300, blank=True)

    class Meta:
        db_table = 'asociacion'
        constraints = [
            models.UniqueConstraint(fields=['inversionista_id'], condition=Q(estado='VIGENTE'),
                                    name='una_asociacion_vigente_por_inversionista'),
            models.CheckConstraint(condition=Q(monto_autorizado__gte=0), name='monto_autorizado_no_negativo'),
            models.CheckConstraint(condition=Q(monto_usado__gte=0), name='monto_usado_no_negativo'),
        ]
        indexes = [models.Index(fields=['comisionista_id', 'estado'], name='asociacion_comisionista_idx')]

    @property
    def disponible(self) -> Decimal:
        return max(Decimal('0'), self.monto_autorizado - self.monto_usado)


class Plan(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = 'PENDIENTE', 'Esperando respuesta del cliente'
        APROBADO = 'APROBADO', 'Aprobado: órdenes firmadas'
        RECHAZADO = 'RECHAZADO', 'Rechazado por el cliente'
        EXPIRADO = 'EXPIRADO', 'Sin respuesta a tiempo'
        CANCELADO = 'CANCELADO', 'Cancelado (asociación terminada o retirado)'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    asociacion = models.ForeignKey(Asociacion, on_delete=models.PROTECT, related_name='planes')
    titulo = models.CharField(max_length=120)
    justificacion = models.TextField(max_length=2000, blank=True)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE)
    total_estimado = models.DecimalField(max_digits=14, decimal_places=2)
    creado_en = models.DateTimeField(auto_now_add=True)
    vence_en = models.DateTimeField()
    respondido_en = models.DateTimeField(null=True, blank=True)
    motivo_rechazo = models.CharField(max_length=300, blank=True)

    class Meta:
        db_table = 'plan'
        indexes = [models.Index(fields=['asociacion', 'estado'], name='plan_asociacion_idx')]

    # --- patrón State: el Plan es el Context -------------------------------------------
    # El ciclo de vida (PENDIENTE → APROBADO/RECHAZADO/EXPIRADO/CANCELADO) y sus transiciones
    # válidas viven en ``asesoria.estados``. El Plan delega en el objeto de estado para que
    # nunca quede en un estado imposible (ver patrones-diseno-propuestas.md, ms12 · State).

    @property
    def estado_patron(self) -> 'estados.EstadoPlan':
        """El objeto State que corresponde al valor guardado en ``estado``."""
        return estados.estado_de(self.estado)

    def aprobar(self, accion: 'estados.Accion | None' = None) -> None:
        """El cliente aprueba: cada ítem se firma como orden (efecto en ``accion``)."""
        self.estado_patron.aprobar(self, accion)

    def rechazar(self, accion: 'estados.Accion | None' = None) -> None:
        self.estado_patron.rechazar(self, accion)

    def retirar(self, accion: 'estados.Accion | None' = None) -> None:
        self.estado_patron.retirar(self, accion)

    def cancelar(self, accion: 'estados.Accion | None' = None) -> None:
        self.estado_patron.cancelar(self, accion)

    def vencer(self, accion: 'estados.Accion | None' = None) -> None:
        self.estado_patron.vencer(self, accion)


class ItemPlan(models.Model):
    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name='items')
    ticker = models.CharField(max_length=12)
    mercado_codigo = models.CharField(max_length=10)
    lado = models.CharField(max_length=6)
    tipo_orden = models.CharField(max_length=12)
    cantidad = models.DecimalField(max_digits=12, decimal_places=0)
    precio_limite = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    total_estimado = models.DecimalField(max_digits=14, decimal_places=2)
    # Se asigna al aprobar: es el id de la orden en ms04.
    orden_id = models.UUIDField(null=True, blank=True, unique=True)

    class Meta:
        db_table = 'item_plan'


class OrdenFirmada(models.Model):
    class Origen(models.TextChoices):
        MANDATO = 'MANDATO', 'Dentro del monto de libre manejo'
        PLAN = 'PLAN', 'Plan aprobado por el cliente'
        REVISION = 'REVISION', 'Orden del cliente revisada y firmada por el comisionista'

    orden_id = models.UUIDField(primary_key=True)
    asociacion = models.ForeignKey(Asociacion, on_delete=models.PROTECT, related_name='ordenes')
    origen = models.CharField(max_length=8, choices=Origen.choices)
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, null=True, blank=True, related_name='ordenes')
    ticker = models.CharField(max_length=12)
    mercado_codigo = models.CharField(max_length=10)
    lado = models.CharField(max_length=6)
    tipo_orden = models.CharField(max_length=12)
    cantidad = models.DecimalField(max_digits=12, decimal_places=0)
    precio_limite = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    total_estimado = models.DecimalField(max_digits=14, decimal_places=2)
    firmada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'orden_firmada'
        indexes = [models.Index(fields=['asociacion', '-firmada_en'], name='orden_asociacion_idx')]


class SolicitudRevision(models.Model):
    """Orden que el cliente arma y envía a su comisionista para que la revise (HU-62, CU-19).

    Mientras está PENDIENTE no existe en ms04 ni reserva saldo: si el comisionista la firma
    sale como ``OrdenFirmada`` (origen REVISION); si la rechaza, vence o el cliente la
    cancela, no hay nada que liberar.
    """

    class Estado(models.TextChoices):
        PENDIENTE = 'PENDIENTE', 'Esperando la revisión del comisionista'
        FIRMADA = 'FIRMADA', 'Firmada por el comisionista'
        RECHAZADA = 'RECHAZADA', 'Rechazada por el comisionista'
        EXPIRADA = 'EXPIRADA', 'Sin revisión a tiempo'
        CANCELADA = 'CANCELADA', 'Cancelada (por el cliente o al terminar la asociación)'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    asociacion = models.ForeignKey(Asociacion, on_delete=models.PROTECT, related_name='solicitudes')
    ticker = models.CharField(max_length=12)
    mercado_codigo = models.CharField(max_length=10)
    lado = models.CharField(max_length=6)
    tipo_orden = models.CharField(max_length=12)
    cantidad = models.DecimalField(max_digits=12, decimal_places=0)
    precio_limite = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    precio_stop = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    total_estimado = models.DecimalField(max_digits=14, decimal_places=2)
    nota_cliente = models.CharField(max_length=500, blank=True)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE)
    creada_en = models.DateTimeField(auto_now_add=True)
    vence_en = models.DateTimeField()
    respondida_en = models.DateTimeField(null=True, blank=True)
    motivo_rechazo = models.CharField(max_length=300, blank=True)
    # Id de la orden en ms04 cuando el comisionista la firma.
    orden_id = models.UUIDField(null=True, blank=True, unique=True)

    class Meta:
        db_table = 'solicitud_revision'
        indexes = [models.Index(fields=['asociacion', 'estado'], name='solicitud_asociacion_idx')]


class PerfilInversion(models.Model):
    """Perfil de inversión del cliente (HU-65, RF-53, CU-30): cada cambio es una versión nueva.

    Nunca se edita una versión: la vigente es la de mayor ``version``. Es del inversionista,
    no de la asociación, para que lo conserve si cambia de comisionista.
    """

    class Riesgo(models.TextChoices):
        CONSERVADOR = 'CONSERVADOR', 'Conservador'
        MODERADO = 'MODERADO', 'Moderado'
        AGRESIVO = 'AGRESIVO', 'Agresivo'

    class Horizonte(models.TextChoices):
        CORTO = 'CORTO', 'Menos de 1 año'
        MEDIANO = 'MEDIANO', 'De 1 a 5 años'
        LARGO = 'LARGO', 'Más de 5 años'

    id = models.BigAutoField(primary_key=True)
    inversionista_id = models.UUIDField()
    version = models.PositiveIntegerField()
    # Desde el 02-dic lo calcula ms12 (servicios/riesgo.py): Bajo = CONSERVADOR,
    # Medio = MODERADO, Alto = AGRESIVO. Las versiones anteriores lo eligió el cliente.
    nivel_riesgo = models.CharField(max_length=12, choices=Riesgo.choices)
    horizonte = models.CharField(max_length=8, choices=Horizonte.choices)
    objetivos = models.JSONField(default=list)
    tolerancia_perdida = models.PositiveSmallIntegerField()
    notas = models.TextField(max_length=1000, blank=True)
    # Factores del modelo ponderado (nulos en las versiones anteriores al 02-dic).
    ingreso_mensual_usd = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    dependientes = models.PositiveSmallIntegerField(null=True, blank=True)
    # Salario mínimo (USD) con el que se calculó y el puntaje: la versión no cambia si
    # después se actualiza el salario de referencia.
    salario_minimo_usd = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    puntaje_riesgo = models.DecimalField(max_digits=3, decimal_places=2, null=True, blank=True)
    # El comisionista vigente confirma el número de dependientes al revisar el perfil.
    dependientes_confirmados_por = models.UUIDField(null=True, blank=True)
    dependientes_confirmados_en = models.DateTimeField(null=True, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'perfil_inversion'
        constraints = [
            models.UniqueConstraint(fields=['inversionista_id', 'version'], name='perfil_inversion_version_unica'),
            models.CheckConstraint(condition=Q(tolerancia_perdida__lte=100), name='tolerancia_perdida_porcentaje'),
        ]


class Mensaje(models.Model):
    class Rol(models.TextChoices):
        INVERSIONISTA = 'INVERSIONISTA', 'Inversionista'
        COMISIONISTA = 'COMISIONISTA', 'Comisionista'

    id = models.BigAutoField(primary_key=True)
    asociacion = models.ForeignKey(Asociacion, on_delete=models.PROTECT, related_name='mensajes')
    autor_id = models.UUIDField()
    autor_rol = models.CharField(max_length=13, choices=Rol.choices)
    texto = models.TextField(max_length=2000)
    creado_en = models.DateTimeField(auto_now_add=True)
    leido_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'mensaje'
        indexes = [models.Index(fields=['asociacion', 'id'], name='mensaje_asociacion_idx')]


class Bitacora(models.Model):
    """Trazabilidad de la relación: quién hizo qué y cuándo (nunca se edita ni se borra)."""

    id = models.BigAutoField(primary_key=True)
    asociacion = models.ForeignKey(Asociacion, on_delete=models.PROTECT, related_name='bitacora')
    actor_id = models.UUIDField()
    accion = models.CharField(max_length=40)
    detalle = models.JSONField(default=dict)
    ocurrido_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'bitacora'


class EventoOutbox(models.Model):
    """Eventos pendientes de publicar en inf02 (outbox transaccional, como ms05 y ms09)."""

    event_id = models.UUIDField(primary_key=True)
    tipo = models.CharField(max_length=100)
    payload = models.JSONField()
    creado_en = models.DateTimeField(auto_now_add=True)
    publicado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'outbox'
        indexes = [models.Index(fields=['creado_en'], name='outbox_pendientes_idx',
                                condition=Q(publicado_en__isnull=True))]
