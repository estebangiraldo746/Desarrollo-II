import json
import smtplib
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import authenticate
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core import signing
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import (
    AjusteStockForm,
    CajaAperturaForm,
    CajaCierreForm,
    CategoriaForm,
    DevolucionForm,
    DescuentoApprovalForm,
    DescuentoEmailForm,
    IngredienteForm,
    IngresoInventarioForm,
    PagoPedidoForm,
    ProductoForm,
    ProductoIngredienteForm,
    ProductoIngredienteFormSet,
    ReporteVentasForm,
)


DISCOUNT_EMAIL_SALT = "catalog.discount-email-confirmation"
from .models import (
    Categoria,
    Caja,
    DevolucionProducto,
    Ingrediente,
    IngresoInventario,
    Pedido,
    PedidoLinea,
    PedidoLineaIngrediente,
    PagoPedido,
    Producto,
    ProductoIngrediente,
    SolicitudDescuento,
    VentaProducto,
    convertir_cantidad,
)


def _admin_required(request):
    if not request.user.is_staff:
        messages.error(request, "Acceso denegado: se requieren permisos de administrador.")
        return redirect("product_list")
    return None


def _cashier_required(request):
    if request.user.is_staff:
        messages.error(request, "Los administradores no operan ventas.")
        return redirect("product_list")
    return None


def _open_cashbox_for(user):
    return Caja.objects.filter(
        cajera=user, estado=Caja.Estado.ABIERTA
    ).first()


def _require_open_cashbox(request):
    denied = _cashier_required(request)
    if denied:
        return None, denied
    caja = _open_cashbox_for(request.user)
    if caja is None:
        messages.error(request, "Abre una caja antes de operar ventas.")
        return None, redirect("cashbox")
    if caja.requiere_reanudacion:
        messages.warning(request, "Confirma que deseas retomar tu caja abierta.")
        return None, redirect("cashbox")
    return caja, None


def _pending_orders_summary(user):
    orders = list(
        Pedido.objects.filter(creado_por=user)
        .filter(
            Q(estado=Pedido.Estado.BORRADOR)
            | Q(estado=Pedido.Estado.CONFIRMADO, pagado=False)
        )
        .prefetch_related("lineas", "pagos")
    )
    pending_balance = sum(
        (
            _set_pending_order_balance(order)
            for order in orders
        ),
        start=Decimal("0.00"),
    )
    return orders, pending_balance


def _set_pending_order_balance(order):
    order.total_pagado = sum(
        (payment.monto for payment in order.pagos.all()),
        start=Decimal("0.00"),
    )
    order.saldo_pendiente = max(
        order.total - order.total_pagado,
        Decimal("0.00"),
    )
    return order.saldo_pendiente


def _cashbox_summary(caja):
    payment_totals = {
        row["medio"]: row["total"]
        for row in caja.pagos.values("medio").annotate(total=Sum("monto"))
    }
    cash_sales = payment_totals.get(PagoPedido.Medio.EFECTIVO, Decimal("0.00"))
    expected_cash = caja.fondo_inicial + cash_sales
    return {
        "payment_totals": payment_totals,
        "expected_cash": (
            caja.efectivo_esperado
            if caja.efectivo_esperado is not None
            else expected_cash
        ),
    }


@login_required
def cashbox(request):
    denied = _cashier_required(request)
    if denied:
        return denied
    caja = _open_cashbox_for(request.user)
    opening_form = CajaAperturaForm()
    closing_form = CajaCierreForm()
    summary = _cashbox_summary(caja) if caja else None
    if caja and not caja.requiere_reanudacion:
        pending_orders, pending_balance = _pending_orders_summary(request.user)
        pending_count = len(pending_orders)
    else:
        pending_orders, pending_balance = [], Decimal("0.00")
        pending_count = 0
    last_closed = Caja.objects.filter(
        cajera=request.user, estado=Caja.Estado.CERRADA
    ).first()
    return render(
        request,
        "catalog/cashbox.html",
        {
            "caja": caja,
            "opening_form": opening_form,
            "closing_form": closing_form,
            "summary": summary,
            "pending_count": pending_count,
            "pending_balance": pending_balance,
            "pending_orders": pending_orders,
            "last_closed": last_closed,
            "last_closed_summary": _cashbox_summary(last_closed) if last_closed else None,
        },
    )


@login_required
@require_POST
def cashbox_open(request):
    denied = _cashier_required(request)
    if denied:
        return denied
    if _open_cashbox_for(request.user):
        messages.error(request, "Ya tienes una caja abierta.")
        return redirect("cashbox")
    form = CajaAperturaForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Indica un fondo inicial válido para abrir la caja.")
        return redirect("cashbox")
    try:
        with transaction.atomic():
            caja = form.save(commit=False)
            caja.cajera = request.user
            caja.save()
    except IntegrityError:
        messages.error(request, "Ya tienes una caja abierta.")
        return redirect("cashbox")
    messages.success(request, "Caja abierta. Ya puedes registrar pedidos.")
    return redirect("product_list")


@login_required
@require_POST
def cashbox_resume(request):
    denied = _cashier_required(request)
    if denied:
        return denied
    caja = _open_cashbox_for(request.user)
    if caja is None:
        messages.error(request, "No tienes una caja abierta para retomar.")
        return redirect("cashbox")
    caja.requiere_reanudacion = False
    caja.save(update_fields=("requiere_reanudacion",))
    messages.success(request, "Caja retomada.")
    return redirect("cashbox")


@login_required
@require_POST
def cashbox_close(request):
    denied = _cashier_required(request)
    if denied:
        return denied
    caja = _open_cashbox_for(request.user)
    if caja is None or caja.requiere_reanudacion:
        messages.error(request, "Retoma una caja abierta antes de cerrarla.")
        return redirect("cashbox")
    form = CajaCierreForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Indica el efectivo contado para cerrar la caja.")
        return redirect("cashbox")
    pending_orders, pending_balance = _pending_orders_summary(request.user)
    pending_count = len(pending_orders)
    with transaction.atomic():
        caja = Caja.objects.select_for_update().get(
            pk=caja.pk, estado=Caja.Estado.ABIERTA
        )
        summary = _cashbox_summary(caja)
        caja.efectivo_esperado = summary["expected_cash"]
        caja.efectivo_contado = form.cleaned_data["efectivo_contado"]
        caja.diferencia_cierre = caja.efectivo_contado - caja.efectivo_esperado
        caja.pedidos_pendientes = pending_count
        caja.saldo_pendiente = pending_balance
        caja.estado = Caja.Estado.CERRADA
        caja.cerrada_en = timezone.now()
        caja.save(
            update_fields=(
                "efectivo_esperado",
                "efectivo_contado",
                "diferencia_cierre",
                "pedidos_pendientes",
                "saldo_pendiente",
                "estado",
                "cerrada_en",
            )
        )
    messages.success(request, "Caja cerrada. Revisa el resumen del turno.")
    return redirect("cashbox")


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
    caja = None if request.user.is_staff else _open_cashbox_for(request.user)
    puede_vender = bool(
        caja and not caja.requiere_reanudacion and not request.user.is_staff
    )
    productos = Producto.objects.select_related("categoria").prefetch_related(
        "productoingrediente_set__ingrediente"
    ).annotate(ventas_count=Sum("ventas__cantidad"))
    if not request.user.is_staff:
        productos = productos.filter(activo=True)
    productos = list(productos)
    productos_stock_critico = [
        producto
        for producto in productos
        if producto.activo
        and producto.stock_minimo > 0
        and producto.stock_disponible is not None
        and producto.stock_disponible <= producto.stock_minimo
    ]
    categoria_id = request.GET.get("categoria")
    if categoria_id:
        productos = [
            producto
            for producto in productos
            if str(producto.categoria_id) == categoria_id
        ]
    return render(
        request,
        "catalog/pos.html",
        {
            "productos": productos,
            "categorias": Categoria.objects.filter(activa=True),
            "categoria_seleccionada": categoria_id or "",
            "puede_vender": puede_vender,
            "productos_stock_critico": productos_stock_critico,
            "caja_requiere_apertura": not request.user.is_staff and caja is None,
            "caja_requiere_reanudacion": bool(
                caja and caja.requiere_reanudacion
            ),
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
    if request.method == "POST":
        form_is_valid = form.is_valid()
        recipe_is_valid = receta_formset.is_valid()
        if form_is_valid and recipe_is_valid:
            has_recipe = any(
                row.get("ingrediente") and not row.get("DELETE")
                for row in receta_formset.cleaned_data
            )
            if form.cleaned_data["devolvible"] and has_recipe:
                form.add_error(
                    "devolvible",
                    "Un producto devolvible debe usar stock directo y no tener receta.",
                )
            elif not form.cleaned_data["devolvible"] and not has_recipe:
                form.add_error(
                    None,
                    "Asocia al menos un ingrediente o marca el producto como devolvible "
                    "para controlar su stock directo.",
                )
            else:
                with transaction.atomic():
                    producto = form.save()
                    receta_formset.instance = producto
                    receta_formset.save()
                messages.success(
                    request, f"Producto «{producto.nombre}» guardado correctamente."
                )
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
def product_reactivate(request, product_id):
    denied = _admin_required(request)
    if denied:
        return denied
    producto = get_object_or_404(Producto, pk=product_id)
    if producto.activo:
        messages.info(request, f"El producto «{producto.nombre}» ya está activo.")
    else:
        producto.activo = True
        producto.save(update_fields=("activo", "actualizado"))
        messages.success(request, f"Producto «{producto.nombre}» restaurado al catálogo.")
    return redirect("product_edit", product_id=producto.pk)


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
    _caja, denied = _require_open_cashbox(request)
    if denied:
        return denied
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
    _caja, denied = _require_open_cashbox(request)
    if denied:
        return denied
    try:
        submitted_items = json.loads(request.POST.get("items", ""))
        if not isinstance(submitted_items, list) or not submitted_items:
            raise ValueError("Agrega al menos un producto al carrito.")

        quantities = defaultdict(int)
        normalized_items = []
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
            ingredient_ids = item.get("ingredient_ids")
            if ingredient_ids is not None and (
                not isinstance(ingredient_ids, list)
                or any(
                    isinstance(ingredient_id, bool)
                    or not str(ingredient_id).isdigit()
                    for ingredient_id in ingredient_ids
                )
            ):
                raise ValueError("La selección de ingredientes no es válida.")
            normalized_items.append(
                (
                    int(product_id),
                    int(quantity),
                    None
                    if ingredient_ids is None
                    else {int(ingredient_id) for ingredient_id in ingredient_ids},
                )
            )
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

            for producto_id, cantidad in quantities.items():
                producto = productos[producto_id]
                disponible = producto.stock_disponible
                if disponible is not None and disponible < cantidad:
                    raise ValueError(
                        f"No hay suficientes existencias de {producto.nombre}."
                    )

            order = Pedido.objects.create(creado_por=request.user)
            recipe_items = {
                product_id: list(
                    ProductoIngrediente.objects.filter(producto_id=product_id)
                    .select_related("ingrediente")
                    .order_by("ingrediente_id")
                )
                for product_id in productos
            }
            for product_id, quantity, selected_ingredient_ids in normalized_items:
                product = productos[product_id]
                recipe = recipe_items[product_id]
                recipe_ids = {item.ingrediente_id for item in recipe}
                if selected_ingredient_ids is None:
                    selected_ingredient_ids = recipe_ids
                if not selected_ingredient_ids.issubset(recipe_ids):
                    raise ValueError(
                        f"La selección de ingredientes de {product.nombre} no es válida."
                    )

                line = PedidoLinea.objects.create(
                    pedido=order,
                    producto=product,
                    nombre_producto=product.nombre,
                    precio_unitario=product.precio,
                    cantidad=quantity,
                    tiene_receta=bool(recipe),
                )
                PedidoLineaIngrediente.objects.bulk_create(
                    [
                        PedidoLineaIngrediente(
                            linea=line,
                            ingrediente=recipe_item.ingrediente,
                            nombre_ingrediente=recipe_item.ingrediente.nombre,
                            cantidad=recipe_item.cantidad,
                            unidad_cantidad=recipe_item.unidad_cantidad,
                            inventariable=recipe_item.ingrediente.inventariable,
                            incluido=recipe_item.ingrediente_id
                            in selected_ingredient_ids,
                        )
                        for recipe_item in recipe
                    ]
                )
    except (TypeError, json.JSONDecodeError, ValueError) as error:
        messages.error(request, str(error) or "No se pudo procesar el carrito.")
    else:
        messages.success(request, f"Se creó el borrador del pedido {order.numero}.")
        return redirect("order_detail", order_id=order.pk)
    return redirect("product_list")


def _orders_for_user(user):
    orders = Pedido.objects.select_related("creado_por").prefetch_related(
        "lineas__ingredientes"
    )
    if not user.is_staff:
        orders = orders.filter(creado_por=user)
    return orders


def _locked_orders_for_user(user):
    orders = Pedido.objects.all()
    if not user.is_staff:
        orders = orders.filter(creado_por=user)
    return orders.select_for_update()


@login_required
def order_list(request):
    pedidos = _orders_for_user(request.user)
    caja = None if request.user.is_staff else _open_cashbox_for(request.user)
    scope = request.GET.get("scope", "todos")
    if scope == "turno" and caja:
        pedidos = pedidos.filter(creado__gte=caja.abierta_en)
    else:
        scope = "todos"
    return render(
        request,
        "catalog/order_list.html",
        {
            "pedidos": pedidos,
            "order_scope": scope,
            "caja_abierta": bool(caja),
            "es_cajero": not request.user.is_staff,
        },
    )


@login_required
def sales_report(request):
    denied = _admin_required(request)
    if denied:
        return denied

    today = timezone.localdate()
    initial = {
        "fecha_inicio": today.replace(day=1),
        "fecha_fin": today,
    }
    form_data = request.GET or {
        "fecha_inicio": initial["fecha_inicio"].isoformat(),
        "fecha_fin": initial["fecha_fin"].isoformat(),
    }
    form = ReporteVentasForm(form_data)
    reporte = None
    if form.is_valid():
        fecha_inicio = form.cleaned_data["fecha_inicio"]
        fecha_fin = form.cleaned_data["fecha_fin"]
        pedidos_pagados = Pedido.objects.filter(
            estado=Pedido.Estado.CONFIRMADO,
            pagado=True,
            pagado_en__date__range=(fecha_inicio, fecha_fin),
        )
        totales_por_medio = {
            row["medio"]: row["total"]
            for row in PagoPedido.objects.filter(
                pedido__in=pedidos_pagados
            ).values("medio").annotate(total=Sum("monto"))
        }
        pendientes = Pedido.objects.filter(
            Q(estado=Pedido.Estado.BORRADOR)
            | Q(estado=Pedido.Estado.CONFIRMADO, pagado=False),
            creado__date__range=(fecha_inicio, fecha_fin),
        )
        cancelados = Pedido.objects.filter(
            estado=Pedido.Estado.CANCELADO,
            creado__date__range=(fecha_inicio, fecha_fin),
        )
        productos_mas_vendidos = (
            VentaProducto.objects.filter(fecha__date__range=(fecha_inicio, fecha_fin))
            .values("nombre_producto")
            .annotate(unidades=Sum("cantidad"))
            .order_by("-unidades", "nombre_producto")[:10]
        )
        reporte = {
            "fecha_inicio": fecha_inicio,
            "fecha_fin": fecha_fin,
            "pedidos_pagados": pedidos_pagados.count(),
            "pedidos_pendientes": pendientes.count(),
            "pedidos_cancelados": cancelados.count(),
            "total_ingresos": sum(
                totales_por_medio.values(), start=Decimal("0.00")
            ),
            "totales_por_medio": totales_por_medio,
            "productos_mas_vendidos": productos_mas_vendidos,
        }

    return render(
        request,
        "catalog/sales_report.html",
        {"form": form, "reporte": reporte},
    )


@login_required
def order_detail(request, order_id):
    pedido = get_object_or_404(
        _orders_for_user(request.user).prefetch_related(
            "lineas__producto", "lineas__devoluciones"
        ),
        pk=order_id,
    )
    caja = None if request.user.is_staff else _open_cashbox_for(request.user)
    puede_operar = bool(
        caja and not caja.requiere_reanudacion and not request.user.is_staff
    )
    pagos = pedido.pagos.select_related("registrado_por", "caja").all()
    total_pagado = sum(
        (pago.monto for pago in pagos),
        start=Decimal("0.00"),
    )
    saldo_pendiente = max(pedido.total - total_pagado, Decimal("0.00"))
    productos_disponibles = Producto.objects.none()
    if pedido.estado == Pedido.Estado.BORRADOR and puede_operar:
        productos_disponibles = (
            Producto.objects.filter(activo=True)
            .select_related("categoria")
            .prefetch_related("productoingrediente_set__ingrediente")
        )
    for linea in pedido.lineas.all():
        linea.cantidad_devuelta = sum(
            (devolucion.cantidad for devolucion in linea.devoluciones.all()),
            start=0,
        )
        linea.cantidad_devolvible = linea.cantidad - linea.cantidad_devuelta
    return render(
        request,
        "catalog/order_detail.html",
        {
            "pedido": pedido,
            "productos_disponibles": productos_disponibles,
            "pagos": pagos,
            "total_pagado": total_pagado,
            "saldo_pendiente": saldo_pendiente,
            "pago_form": PagoPedidoForm(),
            "devolucion_form": DevolucionForm(),
            "descuento_form": DescuentoApprovalForm(),
            "descuento_email_form": DescuentoEmailForm(),
            "solicitud_descuento_pendiente": pedido.solicitudes_descuento.filter(
                estado=SolicitudDescuento.Estado.PENDIENTE
            ).first(),
            "puede_operar": puede_operar,
            "puede_solicitar_descuento": (
                puede_operar
                and pedido.estado == Pedido.Estado.CONFIRMADO
                and not pedido.pagado
                and pedido.descuento_porcentaje == 0
            ),
        },
    )


@login_required
@require_POST
def order_line_add(request, order_id):
    _caja, denied = _require_open_cashbox(request)
    if denied:
        return denied
    product_id = request.POST.get("product_id", "")
    quantity_value = request.POST.get("quantity", "")
    if (
        not product_id.isdigit()
        or not quantity_value.isdigit()
        or int(quantity_value) < 1
    ):
        messages.error(request, "Selecciona un producto y una cantidad válida.")
        return redirect("order_detail", order_id=order_id)

    product_id = int(product_id)
    quantity = int(quantity_value)
    raw_ingredient_ids = request.POST.getlist(f"ingredient_ids_{product_id}")
    if any(not ingredient_id.isdigit() for ingredient_id in raw_ingredient_ids):
        messages.error(request, "La selección de ingredientes no es válida.")
        return redirect("order_detail", order_id=order_id)
    selected_ingredient_ids = {int(ingredient_id) for ingredient_id in raw_ingredient_ids}

    try:
        with transaction.atomic():
            pedido = get_object_or_404(
                _locked_orders_for_user(request.user),
                pk=order_id,
                estado=Pedido.Estado.BORRADOR,
            )
            producto = get_object_or_404(
                Producto.objects.select_for_update(),
                pk=product_id,
                activo=True,
            )
            receta = list(
                ProductoIngrediente.objects.filter(producto=producto)
                .select_related("ingrediente")
                .order_by("ingrediente_id")
            )
            recipe_ids = {item.ingrediente_id for item in receta}
            if not selected_ingredient_ids.issubset(recipe_ids):
                raise ValueError(
                    f"La selección de ingredientes de {producto.nombre} no es válida."
                )

            existing_quantity = (
                pedido.lineas.filter(producto=producto).aggregate(total=Sum("cantidad"))[
                    "total"
                ]
                or 0
            )
            disponible = producto.stock_disponible
            if (
                disponible is not None
                and existing_quantity + quantity > disponible
            ):
                raise ValueError(
                    f"No hay suficientes existencias de {producto.nombre} "
                    "para agregar esa cantidad."
                )

            linea = PedidoLinea.objects.create(
                pedido=pedido,
                producto=producto,
                nombre_producto=producto.nombre,
                precio_unitario=producto.precio,
                cantidad=quantity,
                tiene_receta=bool(receta),
            )
            PedidoLineaIngrediente.objects.bulk_create(
                [
                    PedidoLineaIngrediente(
                        linea=linea,
                        ingrediente=recipe_item.ingrediente,
                        nombre_ingrediente=recipe_item.ingrediente.nombre,
                        cantidad=recipe_item.cantidad,
                        unidad_cantidad=recipe_item.unidad_cantidad,
                        inventariable=recipe_item.ingrediente.inventariable,
                        incluido=recipe_item.ingrediente_id
                        in selected_ingredient_ids,
                    )
                    for recipe_item in receta
                ]
            )
    except ValueError as error:
        messages.error(request, str(error))
        return redirect("order_detail", order_id=order_id)

    messages.success(request, f"Se agregó {quantity} × {producto.nombre} al pedido.")
    return redirect("order_detail", order_id=order_id)


@login_required
@require_POST
def order_line_remove(request, order_id, line_id):
    _caja, denied = _require_open_cashbox(request)
    if denied:
        return denied
    with transaction.atomic():
        pedido = get_object_or_404(
            _locked_orders_for_user(request.user),
            pk=order_id,
            estado=Pedido.Estado.BORRADOR,
        )
        linea = get_object_or_404(PedidoLinea, pk=line_id, pedido=pedido)
        linea.delete()
    messages.success(request, "Producto retirado del pedido.")
    return redirect("order_detail", order_id=order_id)


@login_required
@require_POST
def order_cancel(request, order_id):
    denied = _cashier_required(request)
    if denied:
        return denied
    with transaction.atomic():
        pedido = get_object_or_404(
            _locked_orders_for_user(request.user),
            pk=order_id,
            estado=Pedido.Estado.BORRADOR,
        )
        pedido.estado = Pedido.Estado.CANCELADO
        pedido.save(update_fields=("estado",))
    messages.success(request, f"El pedido {pedido.numero} fue cancelado.")
    return redirect("order_list")


@login_required
@require_POST
def order_confirm(request, order_id):
    _caja, denied = _require_open_cashbox(request)
    if denied:
        return denied
    try:
        with transaction.atomic():
            pedido = get_object_or_404(
                _locked_orders_for_user(request.user),
                pk=order_id,
            )
            if pedido.estado != Pedido.Estado.BORRADOR:
                raise ValueError("Solo se pueden confirmar pedidos en borrador.")
            lineas = list(
                pedido.lineas.select_for_update()
                .prefetch_related("ingredientes")
                .order_by("pk")
            )
            if not lineas:
                raise ValueError("Agrega al menos un producto antes de confirmar.")

            product_ids = {linea.producto_id for linea in lineas if linea.producto_id}
            productos = {
                producto.pk: producto
                for producto in Producto.objects.select_for_update().filter(
                    pk__in=product_ids
                )
            }
            if any(
                linea.producto_id is None
                or linea.producto_id not in productos
                or not productos[linea.producto_id].activo
                for linea in lineas
            ):
                raise ValueError("Un producto del pedido ya no está disponible.")

            manual_stock = defaultdict(int)
            ingredient_usage = defaultdict(Decimal)
            inventory_ingredient_ids = set()
            for linea in lineas:
                if not linea.tiene_receta:
                    manual_stock[linea.producto_id] += linea.cantidad
                    continue
                for ingredient in linea.ingredientes.all():
                    if not ingredient.inventariable or not ingredient.incluido:
                        continue
                    if ingredient.ingrediente_id is None:
                        raise ValueError(
                            f"El ingrediente {ingredient.nombre_ingrediente} ya no existe."
                        )
                    inventory_ingredient_ids.add(ingredient.ingrediente_id)

            ingredients = {
                ingredient.pk: ingredient
                for ingredient in Ingrediente.objects.select_for_update().filter(
                    pk__in=inventory_ingredient_ids
                )
            }
            for line in lineas:
                if not line.tiene_receta:
                    continue
                for recipe_ingredient in line.ingredientes.all():
                    if not recipe_ingredient.inventariable or not recipe_ingredient.incluido:
                        continue
                    ingredient = ingredients.get(recipe_ingredient.ingrediente_id)
                    if ingredient is None:
                        raise ValueError(
                            f"El ingrediente {recipe_ingredient.nombre_ingrediente} ya no existe."
                        )
                    amount_used = convertir_cantidad(
                        recipe_ingredient.cantidad * line.cantidad,
                        recipe_ingredient.unidad_cantidad,
                        ingredient.unidad,
                    )
                    ingredient_usage[ingredient.pk] += amount_used

            for ingredient_id, amount_used in ingredient_usage.items():
                ingredient = ingredients[ingredient_id]
                if ingredient.cantidad_disponible < amount_used:
                    raise ValueError(
                        f"No hay suficiente {ingredient.nombre} para confirmar el pedido."
                    )
            for product_id, quantity in manual_stock.items():
                product = productos[product_id]
                if product.cantidad_disponible < quantity:
                    raise ValueError(
                        f"No hay suficiente stock de {product.nombre} para confirmar el pedido."
                    )

            for ingredient_id, amount_used in ingredient_usage.items():
                ingredient = ingredients[ingredient_id]
                ingredient.cantidad_disponible -= amount_used
                ingredient.save(update_fields=("cantidad_disponible",))
            for product_id, quantity in manual_stock.items():
                product = productos[product_id]
                product.cantidad_disponible -= quantity
                product.save(update_fields=("cantidad_disponible", "actualizado"))

            pedido.estado = Pedido.Estado.CONFIRMADO
            pedido.confirmado_en = timezone.now()
            pedido.save(update_fields=("estado", "confirmado_en"))
    except (ValueError, ValidationError) as error:
        messages.error(request, str(error))
        return redirect("order_detail", order_id=order_id)
    messages.success(
        request,
        f"Pedido {pedido.numero} confirmado. El inventario fue actualizado.",
    )
    return redirect("order_detail", order_id=order_id)


@login_required
@require_POST
def order_mark_paid(request, order_id):
    caja, denied = _require_open_cashbox(request)
    if denied:
        return denied
    form = PagoPedidoForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Revisa el medio de pago y el valor ingresado.")
        return redirect("order_detail", order_id=order_id)

    try:
        with transaction.atomic():
            pedido = get_object_or_404(
                _locked_orders_for_user(request.user),
                pk=order_id,
                estado=Pedido.Estado.CONFIRMADO,
                pagado=False,
            )
            caja = Caja.objects.select_for_update().get(
                pk=caja.pk,
                cajera=request.user,
                estado=Caja.Estado.ABIERTA,
                requiere_reanudacion=False,
            )
            pagado_previamente = sum(
                (pago.monto for pago in pedido.pagos.all()),
                start=Decimal("0.00"),
            )
            saldo = pedido.total - pagado_previamente
            if saldo <= 0:
                raise ValueError("El pedido ya no tiene saldo pendiente.")

            medio = form.cleaned_data["medio"]
            if medio == PagoPedido.Medio.TARJETA:
                monto_recibido = saldo
                monto_aplicado = saldo
                cambio = Decimal("0.00")
            elif form.cleaned_data["monto"] is None:
                raise ValueError("Indica el valor recibido o pagado.")
            elif medio == PagoPedido.Medio.EFECTIVO:
                monto_recibido = form.cleaned_data["monto"]
                monto_aplicado = min(monto_recibido, saldo)
                cambio = monto_recibido - monto_aplicado
            else:
                monto_recibido = form.cleaned_data["monto"]
                if monto_recibido > saldo:
                    raise ValueError(
                        "El pago por transferencia no puede superar el saldo pendiente."
                    )
                monto_aplicado = monto_recibido
                cambio = Decimal("0.00")

            PagoPedido.objects.create(
                pedido=pedido,
                caja=caja,
                registrado_por=request.user,
                medio=medio,
                monto=monto_aplicado,
                monto_recibido=monto_recibido,
                cambio=cambio,
            )
            total_pagado = pagado_previamente + monto_aplicado
            if total_pagado >= pedido.total:
                pedido.pagado = True
                pedido.pagado_en = timezone.now()
                pedido.save(update_fields=("pagado", "pagado_en"))
                for linea in pedido.lineas.select_related("producto"):
                    VentaProducto.objects.create(
                        producto=linea.producto,
                        nombre_producto=linea.nombre_producto,
                        precio_unitario=linea.precio_unitario,
                        cantidad=linea.cantidad,
                        vendido_por=request.user,
                    )
    except ValueError as error:
        messages.error(request, str(error))
        return redirect("order_detail", order_id=order_id)

    if pedido.pagado:
        message = f"Pago completo del pedido {pedido.numero} registrado."
        if cambio:
            message += f" Cambio a devolver: {cambio}."
        messages.success(request, message)
    else:
        messages.info(
            request,
            f"Abono registrado. Saldo pendiente: {pedido.total - total_pagado}.",
        )
    return redirect("order_detail", order_id=order_id)


@login_required
@require_POST
def order_return(request, order_id, line_id):
    caja, denied = _require_open_cashbox(request)
    if denied:
        return denied
    form = DevolucionForm(request.POST)
    if not form.is_valid():
        errors = "; ".join(
            error for errors in form.errors.values() for error in errors
        )
        messages.error(request, errors or "Revisa los datos de la devolución.")
        return redirect("order_detail", order_id=order_id)

    try:
        with transaction.atomic():
            pedido = get_object_or_404(
                _locked_orders_for_user(request.user),
                pk=order_id,
                estado=Pedido.Estado.CONFIRMADO,
                pagado=True,
            )
            linea = get_object_or_404(
                PedidoLinea.objects.select_for_update(),
                pk=line_id,
                pedido=pedido,
            )
            if linea.producto_id is None:
                raise ValueError("El producto original ya no está disponible.")
            producto = get_object_or_404(
                Producto.objects.select_for_update(), pk=linea.producto_id
            )
            if not producto.devolvible:
                raise ValueError("Este producto no está habilitado para devoluciones.")
            if ProductoIngrediente.objects.filter(producto=producto).exists():
                raise ValueError(
                    "Solo se pueden devolver productos controlados por stock directo."
                )
            caja_actual = Caja.objects.select_for_update().filter(
                pk=caja.pk,
                cajera=request.user,
                estado=Caja.Estado.ABIERTA,
                requiere_reanudacion=False,
            ).first()
            if caja_actual is None:
                raise ValueError("La caja ya no está abierta para registrar devoluciones.")
            cantidad_devuelta = (
                linea.devoluciones.aggregate(total=Sum("cantidad"))["total"] or 0
            )
            cantidad_solicitada = form.cleaned_data["cantidad"]
            if cantidad_solicitada > linea.cantidad - cantidad_devuelta:
                raise ValueError(
                    "La cantidad supera las unidades todavía disponibles para devolver."
                )

            DevolucionProducto.objects.create(
                linea=linea,
                caja=caja_actual,
                registrada_por=request.user,
                cantidad=cantidad_solicitada,
                empaque_verificado=form.cleaned_data["empaque_verificado"],
                motivo=form.cleaned_data["motivo"],
            )
            producto.cantidad_disponible += Decimal(cantidad_solicitada)
            producto.save(update_fields=("cantidad_disponible", "actualizado"))
    except ValueError as error:
        messages.error(request, str(error))
        return redirect("order_detail", order_id=order_id)

    messages.success(
        request,
        f"Se registró la devolución de {cantidad_solicitada} × "
        f"{linea.nombre_producto} y se reingresó al inventario. "
        "No se registró un reembolso de dinero.",
    )
    return redirect("order_detail", order_id=order_id)


@login_required
@require_POST
def order_discount_approve(request, order_id):
    caja, denied = _require_open_cashbox(request)
    if denied:
        return denied
    form = DescuentoApprovalForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Revisa el porcentaje y la autorización del administrador.")
        return redirect("order_detail", order_id=order_id)

    admin_user = authenticate(
        request,
        username=form.cleaned_data["admin_username"],
        password=form.cleaned_data["admin_password"],
    )
    if admin_user is None or not admin_user.is_staff:
        messages.error(request, "Las credenciales no corresponden a un administrador activo.")
        return redirect("order_detail", order_id=order_id)

    try:
        with transaction.atomic():
            pedido = get_object_or_404(
                _locked_orders_for_user(request.user),
                pk=order_id,
                estado=Pedido.Estado.CONFIRMADO,
                pagado=False,
            )
            caja = Caja.objects.select_for_update().get(
                pk=caja.pk,
                cajera=request.user,
                estado=Caja.Estado.ABIERTA,
                requiere_reanudacion=False,
            )
            if pedido.descuento_porcentaje > 0:
                raise ValueError("Este pedido ya tiene un descuento autorizado.")
            if pedido.pagos.exists():
                raise ValueError("No se puede cambiar el descuento después de recibir un abono.")

            aprobada = (
                form.cleaned_data["decision"]
                == DescuentoApprovalForm.DECISION_APPROVE
            )
            solicitud_pendiente = pedido.solicitudes_descuento.select_for_update().filter(
                estado=SolicitudDescuento.Estado.PENDIENTE
            ).first()
            estado = (
                SolicitudDescuento.Estado.APROBADA
                if aprobada
                else SolicitudDescuento.Estado.RECHAZADA
            )
            if solicitud_pendiente:
                solicitud_pendiente.autorizada_por = admin_user
                solicitud_pendiente.porcentaje = form.cleaned_data["porcentaje"]
                solicitud_pendiente.estado = estado
                solicitud_pendiente.resuelta_en = timezone.now()
                solicitud_pendiente.save(
                    update_fields=("autorizada_por", "porcentaje", "estado", "resuelta_en")
                )
            else:
                SolicitudDescuento.objects.create(
                    pedido=pedido,
                    solicitada_por=request.user,
                    autorizada_por=admin_user,
                    porcentaje=form.cleaned_data["porcentaje"],
                    estado=estado,
                    resuelta_en=timezone.now(),
                )
            if aprobada:
                pedido.descuento_porcentaje = form.cleaned_data["porcentaje"]
                pedido.descuento_aprobado_por = admin_user
                pedido.descuento_aplicado_en = timezone.now()
                pedido.save(
                    update_fields=(
                        "descuento_porcentaje",
                        "descuento_aprobado_por",
                        "descuento_aplicado_en",
                    )
                )
    except ValueError as error:
        messages.error(request, str(error))
        return redirect("order_detail", order_id=order_id)

    if aprobada:
        messages.success(
            request,
            f"Descuento de {pedido.descuento_porcentaje}% autorizado por administración.",
        )
    else:
        messages.info(request, "El administrador rechazó la solicitud de descuento.")
    return redirect("order_detail", order_id=order_id)


@login_required
@require_POST
def order_discount_email_request(request, order_id):
    caja, denied = _require_open_cashbox(request)
    if denied:
        return denied
    form = DescuentoEmailForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Revisa el porcentaje solicitado.")
        return redirect("order_detail", order_id=order_id)

    try:
        with transaction.atomic():
            pedido = get_object_or_404(
                _locked_orders_for_user(request.user),
                pk=order_id,
                estado=Pedido.Estado.CONFIRMADO,
                pagado=False,
            )
            Caja.objects.select_for_update().get(
                pk=caja.pk,
                cajera=request.user,
                estado=Caja.Estado.ABIERTA,
                requiere_reanudacion=False,
            )
            if pedido.descuento_porcentaje > 0:
                raise ValueError("Este pedido ya tiene un descuento autorizado.")
            if pedido.pagos.exists():
                raise ValueError("No se puede cambiar el descuento después de recibir un abono.")
            if pedido.solicitudes_descuento.filter(
                estado=SolicitudDescuento.Estado.PENDIENTE
            ).exists():
                raise ValueError("Ya existe una solicitud de descuento pendiente.")

            solicitud = SolicitudDescuento.objects.create(
                pedido=pedido,
                solicitada_por=request.user,
                porcentaje=form.cleaned_data["porcentaje"],
                estado=SolicitudDescuento.Estado.PENDIENTE,
            )
            owners = User.objects.filter(
                is_staff=True,
                is_active=True,
            ).exclude(email="").order_by("pk")
            if not owners.exists():
                raise ValueError(
                    "No hay un administrador activo con correo registrado."
                )

            subject = f"Confirmación de descuento - {pedido.numero}"
            sent_emails = set()
            for owner in owners:
                if owner.email in sent_emails:
                    continue
                sent_emails.add(owner.email)
                token = signing.Signer(
                    salt=DISCOUNT_EMAIL_SALT,
                ).sign(f"{solicitud.pk}:{owner.pk}")
                confirmation_url = request.build_absolute_uri(
                    reverse(
                        "order_discount_email_confirm_short",
                        kwargs={"token": token},
                    )
                )
                body = (
                    f"Se solicitó un descuento de {solicitud.porcentaje}% "
                    f"para el pedido {pedido.numero}.\n\n"
                    f"Abre este enlace para revisar y confirmar el descuento:\n"
                    f"{confirmation_url}\n\n"
                    "Si no confirmas el descuento, el pedido conservará su precio actual."
                )
                sent = send_mail(
                    subject,
                    body,
                    settings.DEFAULT_FROM_EMAIL,
                    [owner.email],
                    fail_silently=False,
                )
                if sent != 1:
                    raise OSError("No se pudo enviar la confirmación por correo.")
    except ValueError as error:
        messages.error(request, str(error))
        return redirect("order_detail", order_id=order_id)
    except (OSError, smtplib.SMTPException) as error:
        messages.error(request, f"No se pudo enviar el correo: {error}")
        return redirect("order_detail", order_id=order_id)

    messages.success(
        request,
        "Se envió la solicitud de confirmación al correo del administrador.",
    )
    return redirect("order_detail", order_id=order_id)


def order_discount_email_confirm(request, token):
    try:
        signed_value = signing.Signer(salt=DISCOUNT_EMAIL_SALT).unsign(token)
        request_id, owner_id = (int(value) for value in signed_value.split(":"))
    except (signing.BadSignature, ValueError, TypeError):
        raise Http404("El enlace de confirmación no es válido.")

    solicitud = get_object_or_404(SolicitudDescuento, pk=request_id)
    if timezone.now() - solicitud.solicitada_en > timedelta(
        seconds=settings.DISCOUNT_APPROVAL_MAX_AGE_SECONDS
    ):
        raise Http404("El enlace de confirmación expiró.")
    owner = get_object_or_404(
        User,
        pk=owner_id,
        is_staff=True,
        is_active=True,
    )
    context = {
        "solicitud": solicitud,
        "owner": owner,
        "confirmada": False,
        "resuelta": solicitud.estado != SolicitudDescuento.Estado.PENDIENTE,
    }

    if request.method == "POST" and solicitud.estado == SolicitudDescuento.Estado.PENDIENTE:
        try:
            with transaction.atomic():
                pedido = Pedido.objects.select_for_update().get(
                    pk=solicitud.pedido_id,
                    estado=Pedido.Estado.CONFIRMADO,
                    pagado=False,
                )
                solicitud = SolicitudDescuento.objects.select_for_update().get(
                    pk=request_id,
                    estado=SolicitudDescuento.Estado.PENDIENTE,
                )
                if pedido.descuento_porcentaje > 0 or pedido.pagos.exists():
                    context["no_disponible"] = True
                else:
                    now = timezone.now()
                    solicitud.estado = SolicitudDescuento.Estado.APROBADA
                    solicitud.autorizada_por = owner
                    solicitud.resuelta_en = now
                    solicitud.save(
                        update_fields=("estado", "autorizada_por", "resuelta_en")
                    )
                    pedido.descuento_porcentaje = solicitud.porcentaje
                    pedido.descuento_aprobado_por = owner
                    pedido.descuento_aplicado_en = now
                    pedido.save(
                        update_fields=(
                            "descuento_porcentaje",
                            "descuento_aprobado_por",
                            "descuento_aplicado_en",
                        )
                    )
                    context["confirmada"] = True
                    context["solicitud"] = solicitud
        except (SolicitudDescuento.DoesNotExist, Pedido.DoesNotExist):
            context["no_disponible"] = True

    return render(request, "catalog/discount_email_confirm.html", context)


@login_required
@require_POST
def order_toggle_print_status(request, order_id):
    with transaction.atomic():
        pedido = get_object_or_404(
            _locked_orders_for_user(request.user),
            pk=order_id,
        )
        if pedido.estado != Pedido.Estado.CONFIRMADO or not pedido.pagado:
            messages.error(
                request,
                "Solo se puede actualizar el estado de impresión de un pedido confirmado y pagado.",
            )
            return redirect("order_detail", order_id=order_id)
        pedido.enviado_a_impresion = not pedido.enviado_a_impresion
        pedido.save(update_fields=("enviado_a_impresion",))

    if pedido.enviado_a_impresion:
        messages.success(request, "La comanda quedó marcada como enviada a impresión.")
    else:
        messages.success(request, "Se quitó la marca de enviada a impresión.")
    return redirect("order_detail", order_id=order_id)


@login_required
def order_ticket(request, order_id):
    pedido = get_object_or_404(_orders_for_user(request.user), pk=order_id)
    if pedido.estado != Pedido.Estado.CONFIRMADO or not pedido.pagado:
        messages.error(
            request, "La comanda estará disponible después de confirmar el pedido y registrar el pago."
        )
        return redirect("order_detail", order_id=order_id)
    return render(request, "catalog/order_ticket.html", {"pedido": pedido})


@login_required
def order_receipt(request, order_id):
    pedido = get_object_or_404(
        _orders_for_user(request.user).prefetch_related("pagos__registrado_por"),
        pk=order_id,
    )
    if pedido.estado != Pedido.Estado.CONFIRMADO or not pedido.pagado:
        messages.error(
            request,
            "El tiquete estará disponible después de completar el pago del pedido.",
        )
        return redirect("order_detail", order_id=order_id)
    pagos = list(pedido.pagos.all())
    return render(
        request,
        "catalog/order_receipt.html",
        {
            "pedido": pedido,
            "pagos": pagos,
            "cajera": pagos[-1].registrado_por if pagos else pedido.creado_por,
            "efectivo_recibido": sum(
                (
                    pago.monto_recibido
                    for pago in pagos
                    if pago.medio == PagoPedido.Medio.EFECTIVO
                ),
                start=Decimal("0.00"),
            ),
            "cambio_entregado": sum(
                (
                    pago.cambio
                    for pago in pagos
                    if pago.medio == PagoPedido.Medio.EFECTIVO
                ),
                start=Decimal("0.00"),
            ),
        },
    )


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
