from django import forms

from .models import (
    Categoria,
    Ingrediente,
    Producto,
    ProductoIngrediente,
    unidades_compatibles,
)


class CategoriaForm(forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ("nombre", "descripcion")
        widgets = {"descripcion": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"


class ProductoForm(forms.ModelForm):
    class Meta:
        model = Producto
        fields = (
            "nombre",
            "precio",
            "categoria",
            "unidad",
            "imagen",
            "cantidad_disponible",
            "descripcion",
        )
        widgets = {
            "precio": forms.NumberInput(attrs={"min": "0", "step": "0.01"}),
            "cantidad_disponible": forms.NumberInput(
                attrs={"min": "0", "step": "0.001"}
            ),
            "descripcion": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["categoria"].queryset = Categoria.objects.filter(activa=True)
        for field in self.fields.values():
            widget = field.widget
            css_class = "form-select" if isinstance(widget, forms.Select) else "form-control"
            widget.attrs["class"] = f"{widget.attrs.get('class', '')} {css_class}".strip()


class IngredienteForm(forms.ModelForm):
    class Meta:
        model = Ingrediente
        fields = ("nombre", "unidad", "cantidad_disponible")
        widgets = {
            "cantidad_disponible": forms.NumberInput(
                attrs={"min": "0", "step": "0.001"}
            )
        }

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
