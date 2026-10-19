import json
from collections import defaultdict
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import (
    AjusteStockForm,
    CategoriaForm,
    IngredienteForm,
    IngresoInventarioForm,
    ProductoForm,
    ProductoIngredienteForm,
    ProductoIngredienteFormSet,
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
def category_list(request):
    denied = _admin_required(request)
    if denied:
        return denied
    return render(
        request,
        "catalog/category_list.html",
        {
            "categorias": Categoria.objects.filter(activa=True).order_by("nombre"),
        },
    )


@login_required
@require_POST
def category_create(request):
    denied = _admin_required(request)
    if denied:
        return denied
    form = CategoriaForm(request.POST)
    if form.is_valid():
        categoria = form.save()
        messages.success(request, f"Categoría «{categoria.nombre}» creada correctamente.")
        return redirect("category_list")
    messages.error(request, "Revisa los datos de la categoría.")
    return redirect("category_list")


@login_required
@require_POST
def category_delete(request, category_id):
    denied = _admin_required(request)
    if denied:
        return denied
    categoria = get_object_or_404(Categoria, pk=category_id)
    if categoria.productos.exists():
        messages.error(
            request,
            "No puedes eliminar una categoría que está siendo usada por productos.",
        )
        return redirect("category_list")
    nombre = categoria.nombre
    categoria.delete()
    messages.success(request, f"Categoría «{nombre}» eliminada.")
    return redirect("category_list")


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
        "catalog/pos.html",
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
    receta_instance = producto or Producto()
    receta_formset = ProductoIngredienteFormSet(
        request.POST if request.method == "POST" else None,
        instance=receta_instance,
    )
    if request.method == "POST" and form.is_valid() and receta_formset.is_valid():
        with transaction.atomic():
            producto = form.save()
            receta_formset.instance = producto
            receta_formset.save()
        messages.success(request, f"Producto «{producto.nombre}» guardado correctamente.")
        return redirect("product_list")

    return render(
        request,
        "catalog/product_form.html",
        {
            "form": form,
            "producto": producto,
            "receta_formset": receta_formset,
            "ingredientes": Ingrediente.objects.filter(activo=True).order_by("nombre"),
        },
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
                    if not item.ingrediente.inventariable:
                        continue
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
@require_POST
def sale_checkout(request):
    try:
        submitted_items = json.loads(request.POST.get("items", ""))
        if not isinstance(submitted_items, list) or not submitted_items:
            raise ValueError("Agrega al menos un producto al carrito.")

        quantities = defaultdict(int)
        for item in submitted_items:
            if not isinstance(item, dict):
                raise ValueError("El carrito contiene un producto inválido.")
            product_id = item.get("product_id")
            quantity = item.get("quantity")
            if (
                isinstance(product_id, bool)
                or isinstance(quantity, bool)
                or not str(product_id).isdigit()
                or not str(quantity).isdigit()
                or int(quantity) < 1
            ):
                raise ValueError("El carrito contiene cantidades inválidas.")
            quantities[int(product_id)] += int(quantity)

        with transaction.atomic():
            productos = {
                producto.pk: producto
                for producto in Producto.objects.select_for_update()
                .filter(pk__in=quantities, activo=True)
                .select_related("categoria")
            }
            if len(productos) != len(quantities):
                raise ValueError("Uno o más productos ya no están disponibles.")

            recetas = list(
                ProductoIngrediente.objects.filter(producto_id__in=productos)
                .select_related("ingrediente")
                .order_by("ingrediente_id")
            )
            tracked_ingredient_ids = {
                item.ingrediente_id
                for item in recetas
                if item.ingrediente.inventariable
            }
            ingredientes = {
                ingrediente.pk: ingrediente
                for ingrediente in Ingrediente.objects.select_for_update().filter(
                    pk__in=tracked_ingredient_ids
                )
            }

            consumos = defaultdict(Decimal)
            productos_con_receta = set()
            for item in recetas:
                productos_con_receta.add(item.producto_id)
                if not item.ingrediente.inventariable:
                    continue
                ingrediente = ingredientes[item.ingrediente_id]
                cantidad_usada = convertir_cantidad(
                    item.cantidad * quantities[item.producto_id],
                    item.unidad_cantidad,
                    ingrediente.unidad,
                )
                consumos[ingrediente.pk] += cantidad_usada

            for ingrediente_id, cantidad_usada in consumos.items():
                ingrediente = ingredientes[ingrediente_id]
                if ingrediente.cantidad_disponible < cantidad_usada:
                    raise ValueError(
                        f"No hay suficiente {ingrediente.nombre} para completar la venta."
                    )

            for producto_id, cantidad in quantities.items():
                if producto_id in productos_con_receta:
                    continue
                producto = productos[producto_id]
                if producto.cantidad_disponible < cantidad:
                    raise ValueError(
                        f"No hay suficiente stock de {producto.nombre}."
                    )

            for ingrediente_id, cantidad_usada in consumos.items():
                ingrediente = ingredientes[ingrediente_id]
                ingrediente.cantidad_disponible -= cantidad_usada
                ingrediente.save(update_fields=("cantidad_disponible",))

            for producto_id, cantidad in quantities.items():
                producto = productos[producto_id]
                if producto_id not in productos_con_receta:
                    producto.cantidad_disponible -= cantidad
                    producto.save(update_fields=("cantidad_disponible", "actualizado"))
                VentaProducto.objects.create(
                    producto=producto,
                    nombre_producto=producto.nombre,
                    precio_unitario=producto.precio,
                    cantidad=cantidad,
                    vendido_por=request.user,
                )
    except (TypeError, json.JSONDecodeError, ValueError) as error:
        messages.error(request, str(error) or "No se pudo procesar el carrito.")
    else:
        messages.success(request, "Venta registrada correctamente.")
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

    form = IngredienteForm(
        request.POST
        if request.method == "POST"
        and ("nombre" in request.POST or "cantidad_inicial" in request.POST)
        else None
    )
    if request.method == "POST":
        if "ingrediente" in request.POST or "cantidad" in request.POST:
            ingreso_form = IngresoInventarioForm(request.POST)
            if ingreso_form.is_valid():
                with transaction.atomic():
                    ingreso = ingreso_form.save(commit=False)
                    ingreso.registrado_por = request.user
                    ingrediente = ingreso.ingrediente
                    cantidad_agregada = ingreso.cantidad_en_unidad_ingrediente()
                    ingrediente.cantidad_disponible += cantidad_agregada
                    ingrediente.save(update_fields=("cantidad_disponible",))
                    ingreso.save()
                messages.success(
                    request,
                    f"Stock actualizado para «{ingrediente.nombre}»: +{cantidad_agregada} {ingrediente.unidad}.",
                )
                return redirect("inventory")
            form = IngredienteForm()
            return render(
                request,
                "catalog/inventory.html",
                {
                    "form": form,
                    "ingredientes": Ingrediente.objects.all(),
                    "ingreso_form": ingreso_form,
                },
            )
        if form.is_valid():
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
            "ingredientes": Ingrediente.objects.filter(activo=True),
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
