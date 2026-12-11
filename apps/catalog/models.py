from decimal import Decimal
from decimal import ROUND_FLOOR, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.contrib.auth.models import User


class UnidadMedida(models.TextChoices):
    GRAMO = "g", "Gramos"
    KILOGRAMO = "kg", "Kilogramos"
    MILILITRO = "ml", "Mililitros"
    LITRO = "l", "Litros"
    UNIDAD = "unidad", "Unidades"


def unidades_compatibles(unidad_a, unidad_b):
    grupos = ({"g", "kg"}, {"ml", "l"}, {"unidad"})
    return any(unidad_a in grupo and unidad_b in grupo for grupo in grupos)


def convertir_cantidad(cantidad, unidad_origen, unidad_destino):
    factores = {"g": Decimal("1"), "kg": Decimal("1000"),
                "ml": Decimal("1"), "l": Decimal("1000"),
                "unidad": Decimal("1")}
    if not unidades_compatibles(unidad_origen, unidad_destino):
        raise ValidationError("No se pueden convertir unidades incompatibles.")
    return cantidad * factores[unidad_origen] / factores[unidad_destino]


class Categoria(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    descripcion = models.TextField(blank=True)
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ("nombre",)
        verbose_name = "categoría"
        verbose_name_plural = "categorías"

    def __str__(self):
        return self.nombre


class Producto(models.Model):
    nombre = models.CharField(max_length=150)
    precio = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    categoria = models.ForeignKey(
        Categoria, on_delete=models.PROTECT, related_name="productos"
    )
    imagen = models.ImageField(upload_to="productos/", blank=True)
    descripcion = models.TextField(blank=True)
    unidad = models.CharField(
        max_length=10, choices=UnidadMedida.choices, default=UnidadMedida.UNIDAD
    )
    cantidad_disponible = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        default=Decimal("0"),
        validators=[MinValueValidator(Decimal("0"))],
    )
    stock_minimo = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        default=Decimal("0"),
        validators=[MinValueValidator(Decimal("0"))],
        verbose_name="Stock mínimo para alerta",
    )
    devolvible = models.BooleanField(
        default=False, verbose_name="Admite devolución sellada"
    )
    activo = models.BooleanField(default=True)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)
    ingredientes = models.ManyToManyField(
        "Ingrediente", through="ProductoIngrediente", related_name="productos"
    )

    class Meta:
        ordering = ("nombre",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(precio__gte=0), name="producto_precio_no_negativo"
            ),
            models.CheckConstraint(
                condition=models.Q(cantidad_disponible__gte=0),
                name="producto_stock_no_negativo",
            ),
            models.CheckConstraint(
                condition=models.Q(stock_minimo__gte=0),
                name="producto_stock_minimo_no_negativo",
            ),
        ]

    def __str__(self):
        return self.nombre

    @property
    def tiene_receta(self):
        return bool(list(self.productoingrediente_set.all()))

    @property
    def stock_disponible(self):
        receta = list(self.productoingrediente_set.all())
        if not receta:
            return self.cantidad_disponible

        receta_inventariable = [
            item for item in receta if item.ingrediente.inventariable
        ]
        if not receta_inventariable:
            return None

        porciones_posibles = []
        for ingrediente_receta in receta_inventariable:
            cantidad_requerida = ingrediente_receta.cantidad_en_unidad_ingrediente()
            if cantidad_requerida <= 0:
                return Decimal("0")
            porciones_posibles.append(
                ingrediente_receta.ingrediente.cantidad_disponible / cantidad_requerida
            )

        return min(porciones_posibles).to_integral_value(rounding=ROUND_FLOOR)


class Ingrediente(models.Model):
    nombre = models.CharField(max_length=150, unique=True)
    unidad = models.CharField(max_length=10, choices=UnidadMedida.choices)
    inventariable = models.BooleanField(default=True)
    cantidad_disponible = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        default=Decimal("0"),
        validators=[MinValueValidator(Decimal("0"))],
    )
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ("nombre",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(cantidad_disponible__gte=0),
                name="ingrediente_stock_no_negativo",
            )
        ]

    def __str__(self):
        return self.nombre


class IngresoInventario(models.Model):
    ingrediente = models.ForeignKey(
        Ingrediente, on_delete=models.PROTECT, related_name="ingresos"
    )
    cantidad = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    unidad = models.CharField(max_length=10, choices=UnidadMedida.choices)
    registrado_por = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True
    )
    fecha = models.DateTimeField(auto_now_add=True)
    observacion = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ("-fecha", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(cantidad__gt=0), name="ingreso_cantidad_positiva"
            )
        ]

    def clean(self):
        super().clean()
        if self.ingrediente_id and not unidades_compatibles(
            self.unidad, self.ingrediente.unidad
        ):
            raise ValidationError(
                {"unidad": "La unidad del ingreso no es compatible con el ingrediente."}
            )

    def cantidad_en_unidad_ingrediente(self):
        return convertir_cantidad(self.cantidad, self.unidad, self.ingrediente.unidad)

    def __str__(self):
        return f"{self.ingrediente}: {self.cantidad} {self.unidad}"


class VentaProducto(models.Model):
    producto = models.ForeignKey(
        Producto, on_delete=models.SET_NULL, null=True, blank=True, related_name="ventas"
    )
    nombre_producto = models.CharField(max_length=150)
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=2)
    cantidad = models.PositiveIntegerField()
    vendido_por = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True
    )
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-fecha", "-pk")

    def __str__(self):
        return f"{self.cantidad} × {self.nombre_producto}"


class Caja(models.Model):
    class Estado(models.TextChoices):
        ABIERTA = "abierta", "Abierta"
        CERRADA = "cerrada", "Cerrada"

    cajera = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="cajas"
    )
    estado = models.CharField(
        max_length=10, choices=Estado.choices, default=Estado.ABIERTA
    )
    fondo_inicial = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    abierta_en = models.DateTimeField(auto_now_add=True)
    cerrada_en = models.DateTimeField(null=True, blank=True)
    efectivo_contado = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    efectivo_esperado = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    diferencia_cierre = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    pedidos_pendientes = models.PositiveIntegerField(default=0)
    saldo_pendiente = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    requiere_reanudacion = models.BooleanField(default=False)

    class Meta:
        ordering = ("-abierta_en", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(fondo_inicial__gte=0),
                name="caja_fondo_inicial_no_negativo",
            ),
            models.UniqueConstraint(
                fields=("cajera",),
                condition=models.Q(estado="abierta"),
                name="una_caja_abierta_por_usuario",
            ),
        ]

    def __str__(self):
        return f"Caja {self.pk} — {self.cajera.username} ({self.get_estado_display()})"


class ProductoIngrediente(models.Model):
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE)
    ingrediente = models.ForeignKey(Ingrediente, on_delete=models.PROTECT)
    cantidad = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.001"))],
    )
    unidad_cantidad = models.CharField(
        max_length=10, choices=UnidadMedida.choices
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("producto", "ingrediente"),
                name="ingrediente_unico_por_producto",
            ),
            models.CheckConstraint(
                condition=models.Q(cantidad__isnull=True) | models.Q(cantidad__gt=0),
                name="receta_cantidad_positiva_o_sin_dato",
            ),
        ]

    def clean(self):
        super().clean()
        if self.ingrediente_id and self.ingrediente.inventariable and self.cantidad is None:
            raise ValidationError({"cantidad": "Indica la cantidad de un ingrediente inventariable."})
        if self.ingrediente_id and not self.ingrediente.inventariable and self.cantidad is not None:
            raise ValidationError({"cantidad": "Un ingrediente no inventariable no requiere cantidad."})
        if self.ingrediente_id and not unidades_compatibles(
            self.unidad_cantidad, self.ingrediente.unidad
        ):
            raise ValidationError(
                {"unidad_cantidad": "La unidad de la receta no es compatible con la del ingrediente."}
            )

    def cantidad_en_unidad_ingrediente(self):
        if self.cantidad is None:
            return None
        return convertir_cantidad(
            self.cantidad, self.unidad_cantidad, self.ingrediente.unidad
        )

    def __str__(self):
        return f"{self.ingrediente} para {self.producto}"


class Pedido(models.Model):
    class Estado(models.TextChoices):
        BORRADOR = "borrador", "Borrador"
        CONFIRMADO = "confirmado", "Confirmado"
        CANCELADO = "cancelado", "Cancelado"

    estado = models.CharField(
        max_length=12, choices=Estado.choices, default=Estado.BORRADOR
    )
    pagado = models.BooleanField(default=False)
    enviado_a_impresion = models.BooleanField(default=False)
    descuento_porcentaje = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[
            MinValueValidator(Decimal("0.00")),
            MaxValueValidator(Decimal("99.00")),
        ],
    )
    descuento_aprobado_por = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="descuentos_pedidos_aprobados",
    )
    descuento_aplicado_en = models.DateTimeField(null=True, blank=True)
    creado_por = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, related_name="pedidos"
    )
    creado = models.DateTimeField(auto_now_add=True)
    confirmado_en = models.DateTimeField(null=True, blank=True)
    pagado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-creado", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    descuento_porcentaje__gte=0,
                    descuento_porcentaje__lte=99,
                ),
                name="pedido_descuento_hasta_99_por_ciento",
            )
        ]

    @property
    def numero(self):
        return f"PED-{self.pk:06d}"

    @property
    def subtotal(self):
        return sum(
            (linea.total for linea in self.lineas.all()),
            start=Decimal("0.00"),
        )

    @property
    def descuento(self):
        return (
            self.subtotal
            * self.descuento_porcentaje
            / Decimal("100")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @property
    def total(self):
        return self.subtotal - self.descuento

    def __str__(self):
        return self.numero


class PagoPedido(models.Model):
    class Medio(models.TextChoices):
        EFECTIVO = "efectivo", "Efectivo"
        TARJETA = "tarjeta", "Tarjeta"
        TRANSFERENCIA = "transferencia", "Transferencia"

    pedido = models.ForeignKey(
        Pedido, on_delete=models.PROTECT, related_name="pagos"
    )
    caja = models.ForeignKey(
        Caja, on_delete=models.PROTECT, related_name="pagos"
    )
    registrado_por = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="pagos_registrados"
    )
    medio = models.CharField(max_length=20, choices=Medio.choices)
    monto = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    monto_recibido = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    cambio = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("registrado_en", "pk")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(monto__gt=0),
                name="pago_pedido_monto_positivo",
            ),
            models.CheckConstraint(
                condition=models.Q(monto_recibido__gte=0),
                name="pago_recibido_no_negativo",
            ),
            models.CheckConstraint(
                condition=models.Q(cambio__gte=0),
                name="pago_cambio_no_negativo",
            ),
        ]

    def __str__(self):
        return f"{self.get_medio_display()} — {self.monto} — {self.pedido}"


class SolicitudDescuento(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        APROBADA = "aprobada", "Aprobada"
        RECHAZADA = "rechazada", "Rechazada"

    pedido = models.ForeignKey(
        Pedido, on_delete=models.PROTECT, related_name="solicitudes_descuento"
    )
    solicitada_por = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="solicitudes_descuento"
    )
    autorizada_por = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="autorizaciones_descuento",
    )
    porcentaje = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[
            MinValueValidator(Decimal("0.01")),
            MaxValueValidator(Decimal("99.00")),
        ],
    )
    estado = models.CharField(max_length=10, choices=Estado.choices)
    solicitada_en = models.DateTimeField(auto_now_add=True)
    resuelta_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-solicitada_en", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(porcentaje__gt=0, porcentaje__lte=99),
                name="solicitud_descuento_hasta_99_por_ciento",
            )
        ]

    def __str__(self):
        return f"{self.porcentaje}% {self.get_estado_display()} — {self.pedido}"


class PedidoLinea(models.Model):
    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name="lineas")
    producto = models.ForeignKey(
        Producto, on_delete=models.SET_NULL, null=True, blank=True
    )
    nombre_producto = models.CharField(max_length=150)
    precio_unitario = models.DecimalField(max_digits=10, decimal_places=2)
    cantidad = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    tiene_receta = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(cantidad__gte=1),
                name="pedido_linea_cantidad_positiva",
            )
        ]

    @property
    def total(self):
        return self.precio_unitario * self.cantidad

    def __str__(self):
        return f"{self.cantidad} × {self.nombre_producto}"


class DevolucionProducto(models.Model):
    linea = models.ForeignKey(
        PedidoLinea, on_delete=models.PROTECT, related_name="devoluciones"
    )
    caja = models.ForeignKey(Caja, on_delete=models.PROTECT, related_name="devoluciones")
    registrada_por = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="devoluciones_registradas"
    )
    cantidad = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    empaque_verificado = models.BooleanField(default=False)
    motivo = models.CharField(max_length=250, blank=True)
    registrada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-registrada_en", "-pk")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(cantidad__gte=1),
                name="devolucion_cantidad_positiva",
            ),
            models.CheckConstraint(
                condition=models.Q(empaque_verificado=True),
                name="devolucion_empaque_verificado",
            ),
        ]

    def __str__(self):
        return f"{self.cantidad} devueltos de {self.linea.nombre_producto}"


class PedidoLineaIngrediente(models.Model):
    linea = models.ForeignKey(
        PedidoLinea, on_delete=models.CASCADE, related_name="ingredientes"
    )
    ingrediente = models.ForeignKey(
        Ingrediente, on_delete=models.SET_NULL, null=True, blank=True
    )
    nombre_ingrediente = models.CharField(max_length=150)
    cantidad = models.DecimalField(
        max_digits=12, decimal_places=3, null=True, blank=True
    )
    unidad_cantidad = models.CharField(max_length=10, blank=True)
    inventariable = models.BooleanField(default=True)
    incluido = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.nombre_ingrediente} para {self.linea}"
