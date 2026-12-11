from decimal import Decimal

from django import forms
from django.forms import inlineformset_factory

from .models import (
    Categoria,
    Caja,
    Ingrediente,
    IngresoInventario,
    PagoPedido,
    Producto,
    ProductoIngrediente,
    unidades_compatibles,
)


class CategoriaChoiceField(forms.ModelChoiceField):
    def clean(self, value):
        if value == "__crear__":
            return None
        return super().clean(value)


class CategoriaForm(forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ("nombre", "descripcion")
        widgets = {
            "descripcion": forms.Textarea(attrs={"rows": 2, "placeholder": "Descripción opcional"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            css_class = "form-control" if not isinstance(widget, forms.Select) else "form-select"
            widget.attrs["class"] = f"{widget.attrs.get('class', '')} {css_class}".strip()


class ProductoForm(forms.ModelForm):
    categoria = CategoriaChoiceField(queryset=Categoria.objects.none(), required=False)
    stock_minimo = forms.DecimalField(
        min_value=Decimal("0"),
        max_digits=12,
        decimal_places=3,
        required=False,
        initial=Decimal("0"),
        label="Stock mínimo para alerta",
        help_text=(
            "Alerta cuando las unidades o porciones disponibles lleguen a este "
            "mínimo. Usa 0 para desactivar la alerta."
        ),
        widget=forms.NumberInput(
            attrs={"min": "0", "step": "0.001", "class": "form-control"}
        ),
    )
    nueva_categoria = forms.CharField(
        max_length=100,
        required=False,
        label="Crear categoría nueva",
        widget=forms.TextInput(attrs={"placeholder": "Escribe el nombre de la categoría"}),
    )

    class Meta:
        model = Producto
        fields = (
            "nombre",
            "precio",
            "categoria",
            "imagen",
            "descripcion",
            "stock_minimo",
            "devolvible",
        )
        widgets = {
            "precio": forms.NumberInput(attrs={"min": "0", "step": "0.01"}),
            "descripcion": forms.Textarea(
                attrs={"rows": 2, "placeholder": "Descripción breve del producto"}
            ),
        }
        help_texts = {
            "devolvible": (
                "Actívalo solo para productos no perecederos con empaque sellado, "
                "como bebidas en botella o lata."
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["categoria"].queryset = Categoria.objects.filter(activa=True)
        self.fields["categoria"].empty_label = "Selecciona una categoría"
        self.fields["categoria"].label = "Añadir a categoría"
        self.fields["categoria"].choices = list(self.fields["categoria"].choices) + [
            ("__crear__", "Crear categoría")
        ]
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                css_class = "form-check-input"
            else:
                css_class = "form-select" if isinstance(widget, forms.Select) else "form-control"
            widget.attrs["class"] = f"{widget.attrs.get('class', '')} {css_class}".strip()

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("stock_minimo") is None:
            cleaned_data["stock_minimo"] = Decimal("0")
        categoria = cleaned_data.get("categoria")
        nueva_categoria = cleaned_data.get("nueva_categoria", "").strip()
        if not categoria and not nueva_categoria:
            self.add_error("categoria", "Selecciona una categoría o crea una nueva.")
        elif categoria and nueva_categoria:
            self.add_error(
                "nueva_categoria",
                "Selecciona una categoría existente o escribe una nueva, no ambas.",
            )
        return cleaned_data

    def save(self, commit=True):
        producto = super().save(commit=False)
        nombre_nueva = self.cleaned_data.get("nueva_categoria", "").strip()
        if nombre_nueva:
            categoria, _ = Categoria.objects.get_or_create(
                nombre__iexact=nombre_nueva,
                defaults={"nombre": nombre_nueva},
            )
            producto.categoria = categoria
        if commit:
            producto.save()
            self.save_m2m()
        return producto


class IngredienteForm(forms.ModelForm):
    no_inventariable = forms.BooleanField(
        required=False,
        label="Sin información porque es un ingrediente no inventariable",
    )
    cantidad_inicial = forms.DecimalField(
        min_value=0,
        max_digits=12,
        decimal_places=3,
        initial=Decimal("0"),
        required=False,
        widget=forms.NumberInput(attrs={"min": "0", "step": "0.001"}),
        label="Stock inicial",
    )

    class Meta:
        model = Ingrediente
        fields = ("nombre", "unidad", "no_inventariable", "cantidad_disponible")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                css_class = "form-check-input"
            else:
                css_class = "form-select" if isinstance(widget, forms.Select) else "form-control"
            widget.attrs["class"] = (
                f"{widget.attrs.get('class', '')} {css_class}".strip()
            )
        if self.instance and self.instance.pk:
            self.fields["no_inventariable"].initial = not self.instance.inventariable
            self.fields.pop("cantidad_inicial")
            self.fields["unidad"].disabled = True
            self.fields["unidad"].help_text = (
                "La unidad se conserva para mantener la consistencia del inventario."
            )
            self.fields["cantidad_disponible"].widget.attrs.update(
                {"min": "0", "step": "0.001"}
            )
            self.fields["cantidad_disponible"].label = "Cantidad disponible"
        else:
            self.fields.pop("cantidad_disponible")

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("no_inventariable"):
            if "cantidad_inicial" in cleaned_data:
                cleaned_data["cantidad_inicial"] = Decimal("0")
            if "cantidad_disponible" in cleaned_data:
                cleaned_data["cantidad_disponible"] = Decimal("0")
        return cleaned_data

    def save(self, commit=True):
        ingrediente = super().save(commit=False)
        ingrediente.inventariable = not self.cleaned_data.get("no_inventariable", False)
        if commit:
            ingrediente.save()
            self.save_m2m()
        return ingrediente


class IngresoInventarioForm(forms.ModelForm):
    class Meta:
        model = IngresoInventario
        fields = ("ingrediente", "cantidad", "unidad", "observacion")
        widgets = {
            "cantidad": forms.NumberInput(attrs={"min": "0.001", "step": "0.001"}),
            "observacion": forms.TextInput(
                attrs={"maxlength": "250", "placeholder": "Opcional"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["ingrediente"].queryset = Ingrediente.objects.filter(
            activo=True, inventariable=True
        )
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                css_class = "form-check-input"
            else:
                css_class = "form-select" if isinstance(widget, forms.Select) else "form-control"
            widget.attrs["class"] = (
                f"{widget.attrs.get('class', '')} {css_class}".strip()
            )

    def clean(self):
        cleaned_data = super().clean()
        ingrediente = cleaned_data.get("ingrediente")
        unidad = cleaned_data.get("unidad")
        if ingrediente and unidad and not unidades_compatibles(
            unidad, ingrediente.unidad
        ):
            self.add_error(
                "unidad", "La unidad debe ser compatible con la del ingrediente."
            )
        return cleaned_data


class AjusteStockForm(forms.Form):
    cantidad_disponible = forms.DecimalField(
        min_value=0,
        max_digits=12,
        decimal_places=3,
        widget=forms.NumberInput(attrs={"min": "0", "step": "0.001"}),
        label="Cantidad real disponible",
    )


class COPDecimalField(forms.DecimalField):
    def to_python(self, value):
        if isinstance(value, str):
            value = value.strip().replace(" ", "")
            if "," in value:
                value = value.replace(".", "").replace(",", ".")
            elif "." in value:
                groups = value.split(".")
                if all(group.isdigit() for group in groups) and all(
                    len(group) == 3 for group in groups[1:]
                ):
                    value = "".join(groups)
        return super().to_python(value)


class CajaAperturaForm(forms.ModelForm):
    fondo_inicial = COPDecimalField(
        min_value=Decimal("0.00"),
        max_digits=12,
        decimal_places=2,
        widget=forms.TextInput(
            attrs={
                "inputmode": "decimal",
                "placeholder": "Ej. 1.000.000",
                "class": "form-control",
            }
        ),
    )

    class Meta:
        model = Caja
        fields = ("fondo_inicial",)


class CajaCierreForm(forms.Form):
    efectivo_contado = forms.DecimalField(
        min_value=Decimal("0.00"),
        max_digits=12,
        decimal_places=2,
        widget=forms.NumberInput(
            attrs={"min": "0", "step": "0.01", "class": "form-control"}
        ),
        label="Efectivo contado al cierre",
    )


class PagoPedidoForm(forms.Form):
    medio = forms.ChoiceField(
        choices=PagoPedido.Medio.choices,
        widget=forms.Select(attrs={"class": "form-select"}),
        label="Medio de pago",
    )
    monto = COPDecimalField(
        min_value=Decimal("0.01"),
        max_digits=12,
        decimal_places=2,
        required=False,
        widget=forms.TextInput(
            attrs={
                "inputmode": "decimal",
                "placeholder": "Ej. 25.000",
                "class": "form-control",
            }
        ),
        label="Valor recibido o pagado",
    )


class DevolucionForm(forms.Form):
    cantidad = forms.IntegerField(
        min_value=1,
        widget=forms.NumberInput(attrs={"min": "1", "step": "1", "class": "form-control"}),
        label="Cantidad devuelta",
    )
    empaque_verificado = forms.BooleanField(
        required=True,
        label="Confirmo que el producto está sin usar y con el empaque sellado",
    )
    motivo = forms.CharField(
        max_length=250,
        required=False,
        widget=forms.TextInput(
            attrs={"maxlength": "250", "class": "form-control", "placeholder": "Opcional"}
        ),
        label="Observación",
    )


class ReporteVentasForm(forms.Form):
    fecha_inicio = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
        label="Desde",
    )
    fecha_fin = forms.DateField(
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
        label="Hasta",
    )

    def clean(self):
        cleaned_data = super().clean()
        fecha_inicio = cleaned_data.get("fecha_inicio")
        fecha_fin = cleaned_data.get("fecha_fin")
        if fecha_inicio and fecha_fin and fecha_inicio > fecha_fin:
            self.add_error("fecha_fin", "La fecha final debe ser igual o posterior a la inicial.")
        return cleaned_data


class DescuentoApprovalForm(forms.Form):
    DECISION_APPROVE = "aprobar"

    porcentaje = forms.DecimalField(
        min_value=Decimal("0.01"),
        max_value=Decimal("99.00"),
        max_digits=5,
        decimal_places=2,
        widget=forms.NumberInput(
            attrs={"min": "0.01", "max": "99", "step": "0.01", "class": "form-control"}
        ),
        label="Porcentaje solicitado",
    )
    decision = forms.ChoiceField(
        choices=(
            (DECISION_APPROVE, "Aprobar descuento"),
            ("rechazar", "Rechazar descuento"),
        ),
        widget=forms.Select(attrs={"class": "form-select"}),
        label="Decisión del administrador",
    )
    admin_username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"autocomplete": "username", "class": "form-control"}),
        label="Usuario administrador",
    )
    admin_password = forms.CharField(
        widget=forms.PasswordInput(
            attrs={"autocomplete": "current-password", "class": "form-control"}
        ),
        label="Contraseña del administrador",
    )


class DescuentoEmailForm(forms.Form):
    porcentaje = forms.DecimalField(
        min_value=Decimal("0.01"),
        max_value=Decimal("99.00"),
        max_digits=5,
        decimal_places=2,
        widget=forms.NumberInput(
            attrs={"min": "0.01", "max": "99", "step": "0.01", "class": "form-control"}
        ),
        label="Porcentaje solicitado",
    )


class ProductoIngredienteForm(forms.ModelForm):
    class Meta:
        model = ProductoIngrediente
        fields = ("ingrediente", "cantidad", "unidad_cantidad")
        widgets = {
            "cantidad": forms.NumberInput(attrs={"min": "0.001", "step": "0.001"})
        }

    def __init__(self, *args, producto=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.producto = producto or getattr(self.instance, "producto", None)
        self.fields["ingrediente"].queryset = Ingrediente.objects.filter(
            activo=True
        ).order_by("nombre")
        self.fields["cantidad"].required = False
        self.fields["unidad_cantidad"].required = False
        self.fields["ingrediente"].widget.attrs["class"] = "form-select"
        self.fields["cantidad"].widget.attrs["class"] = "form-control"
        self.fields["unidad_cantidad"].widget.attrs["class"] = "form-select"

    def clean(self):
        cleaned_data = super().clean()
        ingrediente = cleaned_data.get("ingrediente")
        cantidad = cleaned_data.get("cantidad")
        unidad_cantidad = cleaned_data.get("unidad_cantidad")
        if ingrediente and not ingrediente.inventariable:
            cleaned_data["cantidad"] = None
            cleaned_data["unidad_cantidad"] = ingrediente.unidad
        elif ingrediente and cantidad is None:
            self.add_error("cantidad", "Indica la cantidad de un ingrediente inventariable.")
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        if self.producto:
            instance.producto = self.producto
        if commit:
            instance.save()
        return instance


ProductoIngredienteFormSet = inlineformset_factory(
    Producto,
    ProductoIngrediente,
    form=ProductoIngredienteForm,
    extra=1,
    can_delete=True,
    min_num=0,
    validate_min=False,
)
