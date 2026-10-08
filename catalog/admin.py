from django.contrib import admin

from .models import Categoria, Ingrediente, Producto, ProductoIngrediente


class ProductoIngredienteInline(admin.TabularInline):
    model = ProductoIngrediente
    extra = 1


@admin.register(Producto)
class ProductoAdmin(admin.ModelAdmin):
    list_display = ("nombre", "categoria", "precio", "cantidad_disponible", "unidad", "activo")
    list_filter = ("categoria", "activo", "unidad")
    search_fields = ("nombre",)
    inlines = (ProductoIngredienteInline,)


admin.site.register(Categoria)
admin.site.register(Ingrediente)
