from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import (
    AjusteStockForm,
    IngredienteForm,
    ProductoForm,
    ProductoIngredienteForm,
)
from .models import (
    Categoria,
    Ingrediente,
    IngresoInventario,
    Producto,
    ProductoIngrediente,
    VentaProducto,
    convertir_cantidad,
)


def _admin_required(request):
    if not request.user.is_staff:
        messages.error(request, "Acceso denegado: se requieren permisos de administrador.")
        return redirect("product_list")
    return None


@login_required
def product_list(request):
    productos = Producto.objects.select_related("categoria").prefetch_related(
        "productoingrediente_set__ingrediente"
    )
    if not request.user.is_staff:
        productos = productos.filter(activo=True)
    categoria_id = request.GET.get("categoria")
    if categoria_id:
        productos = productos.filter(categoria_id=categoria_id)
    return render(
        request,
        "catalog/product_list.html",
        {
            "productos": productos,
            "categorias": Categoria.objects.filter(activa=True),
            "categoria_seleccionada": categoria_id or "",
        },
    )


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
        if not producto.productoingrediente_set.exists():
            messages.info(request, "Agrega los ingredientes de la receta o vuelve al catálogo si es una bebida.")
            return redirect("product_recipe", product_id=producto.pk)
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
def product_delete(request, product_id):
    denied = _admin_required(request)
    if denied:
        return denied
    producto = get_object_or_404(Producto, pk=product_id)
    nombre = producto.nombre
    producto.delete()
    messages.success(request, f"Producto «{nombre}» eliminado permanentemente.")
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
@require_POST
def product_sell(request, product_id):
    try:
        cantidad = int(request.POST.get("cantidad", "1"))
    except (TypeError, ValueError):
        cantidad = 0
    if cantidad < 1:
        messages.error(request, "Ingresa una cantidad válida para la venta.")
        return redirect("product_list")

    try:
        with transaction.atomic():
            producto = Producto.objects.select_for_update().get(
                pk=product_id, activo=True
            )
            receta = list(
                ProductoIngrediente.objects.filter(producto=producto).select_related(
                    "ingrediente"
                )
            )
            if receta:
                consumos = []
                for item in receta:
                    ingrediente = Ingrediente.objects.select_for_update().get(
                        pk=item.ingrediente_id
                    )
                    usado = convertir_cantidad(
                        item.cantidad * cantidad,
                        item.unidad_cantidad,
                        ingrediente.unidad,
                    )
                    if ingrediente.cantidad_disponible < usado:
                        raise ValueError(
                            f"No hay suficiente {ingrediente.nombre} para completar la venta."
                        )
                    consumos.append((ingrediente, usado))
                for ingrediente, usado in consumos:
                    ingrediente.cantidad_disponible -= usado
                    ingrediente.save(update_fields=("cantidad_disponible",))
            else:
                if producto.cantidad_disponible < cantidad:
                    raise ValueError(f"No hay suficiente stock de {producto.nombre}.")
                producto.cantidad_disponible -= cantidad
                producto.save(update_fields=("cantidad_disponible", "actualizado"))

            VentaProducto.objects.create(
                producto=producto,
                nombre_producto=producto.nombre,
                precio_unitario=producto.precio,
                cantidad=cantidad,
                vendido_por=request.user,
            )
    except Producto.DoesNotExist:
        return get_object_or_404(Producto, pk=product_id, activo=True)
    except ValueError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Venta registrada: {cantidad} × {producto.nombre}.")
    return redirect("product_list")


@login_required
def ingredient_list(request):
    denied = _admin_required(request)
    if denied:
        return denied
    return redirect("inventory")


@login_required
def inventory(request):
    denied = _admin_required(request)
    if denied:
        return denied

    form = IngredienteForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        cantidad_inicial = form.cleaned_data["cantidad_inicial"] or 0
        with transaction.atomic():
            ingrediente = form.save(commit=False)
            ingrediente.cantidad_disponible = cantidad_inicial
            ingrediente.save()
        messages.success(request, f"Ingrediente «{ingrediente.nombre}» añadido al inventario.")
        return redirect("inventory")

    return render(
        request,
        "catalog/inventory.html",
        {
            "form": form,
            "ingredientes": Ingrediente.objects.all(),
        },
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
        if ingrediente:
            form.save()
            messages.success(request, "Ingrediente actualizado correctamente.")
        else:
            cantidad_inicial = form.cleaned_data["cantidad_inicial"] or 0
            with transaction.atomic():
                ingrediente = form.save(commit=False)
                ingrediente.cantidad_disponible = 0
                ingrediente.save()
                if cantidad_inicial > 0:
                    ingreso = IngresoInventario.objects.create(
                        ingrediente=ingrediente,
                        cantidad=cantidad_inicial,
                        unidad=ingrediente.unidad,
                        registrado_por=request.user,
                        observacion="Stock inicial",
                    )
                    ingrediente.cantidad_disponible = ingreso.cantidad_en_unidad_ingrediente()
                    ingrediente.save(update_fields=("cantidad_disponible",))
            messages.success(request, "Ingrediente registrado en el inventario.")
        return redirect("inventory")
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
    if ProductoIngrediente.objects.filter(ingrediente=ingrediente).exists():
        messages.error(
            request,
            "No puedes eliminar un ingrediente asociado a una receta de producto.",
        )
        return redirect("inventory")

    nombre = ingrediente.nombre
    with transaction.atomic():
        # Inventory entries are only history for this ingredient. Remove them
        # together so they do not block deletion when no recipe uses it.
        IngresoInventario.objects.filter(ingrediente=ingrediente).delete()
        ingrediente.delete()
    messages.success(request, f"Ingrediente «{nombre}» eliminado del inventario.")
    return redirect("inventory")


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
