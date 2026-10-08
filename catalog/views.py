from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import (
    AjusteStockForm,
    CategoriaForm,
    IngredienteForm,
    ProductoForm,
    ProductoIngredienteForm,
)
from .models import Categoria, Ingrediente, Producto, ProductoIngrediente


def _admin_required(request):
    if not request.user.is_staff:
        messages.error(request, "Acceso denegado: se requieren permisos de administrador.")
        return redirect("dashboard")
    return None


@login_required
def product_list(request):
    productos = Producto.objects.select_related("categoria").prefetch_related(
        "productoingrediente_set__ingrediente"
    )
    if not request.user.is_staff:
        productos = productos.filter(activo=True)
    return render(request, "catalog/product_list.html", {"productos": productos})


@login_required
def product_form(request, product_id=None):
    denied = _admin_required(request)
    if denied:
        return denied

    producto = get_object_or_404(Producto, pk=product_id) if product_id else None
    form = ProductoForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
        instance=producto,
    )
    if request.method == "POST" and form.is_valid():
        producto = form.save()
        messages.success(request, f"Producto «{producto.nombre}» guardado correctamente.")
        return redirect("product_list")

    return render(
        request,
        "catalog/product_form.html",
        {"form": form, "producto": producto},
    )


@login_required
@require_POST
def product_deactivate(request, product_id):
    denied = _admin_required(request)
    if denied:
        return denied
    producto = get_object_or_404(Producto, pk=product_id)
    producto.activo = False
    producto.save(update_fields=("activo", "actualizado"))
    messages.success(request, f"Producto «{producto.nombre}» retirado del catálogo.")
    return redirect("product_list")


@login_required
@require_POST
def product_stock(request, product_id):
    denied = _admin_required(request)
    if denied:
        return denied
    producto = get_object_or_404(Producto, pk=product_id, activo=True)
    form = AjusteStockForm(request.POST)
    if form.is_valid():
        producto.cantidad_disponible = form.cleaned_data["cantidad_disponible"]
        producto.save(update_fields=("cantidad_disponible", "actualizado"))
        messages.success(request, f"Inventario de «{producto.nombre}» actualizado.")
    else:
        messages.error(request, "Ingresa una cantidad válida, mayor o igual a cero.")
    return redirect("product_list")


@login_required
def category_list(request):
    denied = _admin_required(request)
    if denied:
        return denied
    return render(
        request,
        "catalog/category_list.html",
        {"categorias": Categoria.objects.all()},
    )


@login_required
def category_form(request, category_id=None):
    denied = _admin_required(request)
    if denied:
        return denied
    categoria = get_object_or_404(Categoria, pk=category_id) if category_id else None
    form = CategoriaForm(
        request.POST if request.method == "POST" else None,
        instance=categoria,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Categoría guardada correctamente.")
        return redirect("category_list")
    return render(
        request,
        "catalog/category_form.html",
        {"form": form, "categoria": categoria},
    )


@login_required
@require_POST
def category_delete(request, category_id):
    denied = _admin_required(request)
    if denied:
        return denied
    categoria = get_object_or_404(Categoria, pk=category_id)
    try:
        categoria.delete()
    except ProtectedError:
        messages.error(
            request,
            "No puedes eliminar una categoría que tiene productos asociados. "
            "Reasigna primero esos productos.",
        )
    else:
        messages.success(request, "Categoría eliminada.")
    return redirect("category_list")


@login_required
def ingredient_list(request):
    denied = _admin_required(request)
    if denied:
        return denied
    return render(
        request,
        "catalog/ingredient_list.html",
        {"ingredientes": Ingrediente.objects.all()},
    )


@login_required
def ingredient_form(request, ingredient_id=None):
    denied = _admin_required(request)
    if denied:
        return denied
    ingrediente = (
        get_object_or_404(Ingrediente, pk=ingredient_id) if ingredient_id else None
    )
    form = IngredienteForm(
        request.POST if request.method == "POST" else None,
        instance=ingrediente,
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Ingrediente guardado correctamente.")
        return redirect("ingredient_list")
    return render(
        request,
        "catalog/ingredient_form.html",
        {"form": form, "ingrediente": ingrediente},
    )


@login_required
@require_POST
def ingredient_delete(request, ingredient_id):
    denied = _admin_required(request)
    if denied:
        return denied
    ingrediente = get_object_or_404(Ingrediente, pk=ingredient_id)
    try:
        ingrediente.delete()
    except ProtectedError:
        messages.error(
            request,
            "No puedes eliminar un ingrediente asociado a una receta.",
        )
    else:
        messages.success(request, "Ingrediente eliminado.")
    return redirect("ingredient_list")


@login_required
def product_recipe(request, product_id):
    denied = _admin_required(request)
    if denied:
        return denied
    producto = get_object_or_404(Producto, pk=product_id)
    form = ProductoIngredienteForm(
        request.POST if request.method == "POST" else None,
        producto=producto,
    )
    if request.method == "POST" and form.is_valid():
        ingrediente = form.cleaned_data["ingrediente"]
        if ProductoIngrediente.objects.filter(
            producto=producto, ingrediente=ingrediente
        ).exists():
            form.add_error("ingrediente", "Este ingrediente ya está en la receta.")
        else:
            form.save()
            messages.success(request, "Ingrediente agregado a la receta.")
            return redirect("product_recipe", product_id=producto.pk)
    return render(
        request,
        "catalog/product_recipe.html",
        {
            "producto": producto,
            "form": form,
            "receta": producto.productoingrediente_set.select_related("ingrediente"),
        },
    )


@login_required
@require_POST
def recipe_remove(request, product_id, recipe_id):
    denied = _admin_required(request)
    if denied:
        return denied
    receta = get_object_or_404(
        ProductoIngrediente, pk=recipe_id, producto_id=product_id
    )
    receta.delete()
    messages.success(request, "Ingrediente retirado de la receta.")
    return redirect("product_recipe", product_id=product_id)
