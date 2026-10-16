from decimal import Decimal

from django import forms

from .models import (
    Categoria,
    Ingrediente,
    IngresoInventario,
    Producto,
    ProductoIngrediente,
    unidades_compatibles,
)


class CategoriaChoiceField(forms.ModelChoiceField):
    def clean(self, value):
        if value == "__crear__":
            return None
        return super().clean(value)


class ProductoForm(forms.ModelForm):
    categoria = CategoriaChoiceField(queryset=Categoria.objects.none(), required=False)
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
        )
        widgets = {
            "precio": forms.NumberInput(attrs={"min": "0", "step": "0.01"}),
            "descripcion": forms.Textarea(
                attrs={"rows": 2, "placeholder": "Descripción breve del producto"}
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
            css_class = "form-select" if isinstance(widget, forms.Select) else "form-control"
            widget.attrs["class"] = f"{widget.attrs.get('class', '')} {css_class}".strip()

    def clean(self):
        cleaned_data = super().clean()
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
        fields = ("nombre", "unidad", "cantidad_disponible")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            css_class = (
                "form-select" if isinstance(widget, forms.Select) else "form-control"
            )
            widget.attrs["class"] = (
                f"{widget.attrs.get('class', '')} {css_class}".strip()
            )
        if self.instance and self.instance.pk:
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
        self.fields["ingrediente"].queryset = Ingrediente.objects.filter(activo=True)
        for field in self.fields.values():
            widget = field.widget
            css_class = (
                "form-select" if isinstance(widget, forms.Select) else "form-control"
            )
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


class ProductoIngredienteForm(forms.ModelForm):
    class Meta:
        model = ProductoIngrediente
        fields = ("ingrediente", "cantidad", "unidad_cantidad")
        widgets = {
            "cantidad": forms.NumberInput(attrs={"min": "0.001", "step": "0.001"})
        }

    def __init__(self, *args, producto, **kwargs):
        self.producto = producto
        super().__init__(*args, **kwargs)
        self.fields["ingrediente"].queryset = Ingrediente.objects.filter(activo=True)
        self.fields["ingrediente"].widget.attrs["class"] = "form-select"
        self.fields["cantidad"].widget.attrs["class"] = "form-control"
        self.fields["unidad_cantidad"].widget.attrs["class"] = "form-select"

    def clean(self):
        cleaned_data = super().clean()
        ingrediente = cleaned_data.get("ingrediente")
        unidad_cantidad = cleaned_data.get("unidad_cantidad")
        if ingrediente and unidad_cantidad and not unidades_compatibles(
            unidad_cantidad, ingrediente.unidad
        ):
            self.add_error(
                "unidad_cantidad",
                "La unidad de la receta no es compatible con la del ingrediente.",
            )
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.producto = self.producto
        if commit:
            instance.save()
        return instance
