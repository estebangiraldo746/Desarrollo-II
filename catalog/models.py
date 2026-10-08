from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models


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


class Ingrediente(models.Model):
    nombre = models.CharField(max_length=150, unique=True)
    unidad = models.CharField(max_length=10, choices=UnidadMedida.choices)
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


class ProductoIngrediente(models.Model):
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE)
    ingrediente = models.ForeignKey(Ingrediente, on_delete=models.PROTECT)
    cantidad = models.DecimalField(
        max_digits=12,
        decimal_places=3,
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
                condition=models.Q(cantidad__gt=0), name="receta_cantidad_positiva"
            ),
        ]

    def clean(self):
        super().clean()
        if (
            self.ingrediente_id
            and not unidades_compatibles(
                self.unidad_cantidad, self.ingrediente.unidad
            )
        ):
            raise ValidationError(
                {"unidad_cantidad": "La unidad de la receta no es compatible con la del ingrediente."}
            )

    def cantidad_en_unidad_ingrediente(self):
        return convertir_cantidad(
            self.cantidad, self.unidad_cantidad, self.ingrediente.unidad
        )

    def __str__(self):
        return f"{self.ingrediente} para {self.producto}"
