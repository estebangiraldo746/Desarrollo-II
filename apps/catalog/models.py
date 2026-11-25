from decimal import Decimal
from decimal import ROUND_FLOOR

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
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
    creado_por = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, related_name="pedidos"
    )
    creado = models.DateTimeField(auto_now_add=True)
    confirmado_en = models.DateTimeField(null=True, blank=True)
    pagado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-creado", "-pk")

    @property
    def numero(self):
        return f"PED-{self.pk:06d}"

    @property
    def total(self):
        return sum(
            (linea.total for linea in self.lineas.all()),
            start=Decimal("0.00"),
        )

    def __str__(self):
        return self.numero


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
