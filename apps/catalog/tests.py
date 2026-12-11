from io import BytesIO, StringIO
import json
from urllib.parse import urlsplit
from datetime import timedelta
from tempfile import TemporaryDirectory
from decimal import Decimal

from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import Sum
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from .forms import CajaAperturaForm, PagoPedidoForm, ProductoIngredienteForm
from .templatetags.catalog_extras import currency_cop
from .models import (
    Caja,
    Categoria,
    DevolucionProducto,
    Ingrediente,
    IngresoInventario,
    PagoPedido,
    Pedido,
    PedidoLinea,
    Producto,
    ProductoIngrediente,
    SolicitudDescuento,
    VentaProducto,
)


class CatalogAccessTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="admin_catalogo",
            password="ClaveSegura123!",
            is_staff=True,
        )
        self.cashier = User.objects.create_user(
            username="cajera_catalogo",
            password="ClaveSegura123!",
            is_staff=False,
        )
        self.category = Categoria.objects.create(nombre="Bebidas")
        self.cashbox = Caja.objects.create(
            cajera=self.cashier,
            fondo_inicial=Decimal("0.00"),
        )

    def test_currency_filter_uses_thousands_dot(self):
        self.assertEqual(currency_cop(Decimal("3000")), "$3.000")
        self.assertEqual(currency_cop(Decimal("15000")), "$15.000")
        self.assertEqual(currency_cop(Decimal("1250000")), "$1.250.000")

    def test_admin_can_create_direct_stock_returnable_product_with_critical_limit(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            "/catalogo/crear/",
            {
                "nombre": "Bebida sellada",
                "precio": "2500",
                "categoria": self.category.pk,
                "stock_minimo": "3",
                "devolvible": "on",
                "productoingrediente_set-TOTAL_FORMS": "1",
                "productoingrediente_set-INITIAL_FORMS": "0",
                "productoingrediente_set-MIN_NUM_FORMS": "0",
                "productoingrediente_set-MAX_NUM_FORMS": "1000",
            },
        )

        self.assertRedirects(response, "/catalogo/")
        product = Producto.objects.get(nombre="Bebida sellada")
        self.assertTrue(product.devolvible)
        self.assertEqual(product.stock_minimo, Decimal("3"))
        self.assertFalse(ProductoIngrediente.objects.filter(producto=product).exists())

    def test_returnable_option_uses_checkbox_styling_and_label(self):
        self.client.force_login(self.admin)

        response = self.client.get("/catalogo/crear/")

        devolvible_field = response.context["form"]["devolvible"]
        self.assertEqual(
            devolvible_field.field.widget.attrs["class"],
            "form-check-input",
        )
        self.assertContains(
            response,
            '<label class="form-check-label" for="id_devolvible">',
        )

    def test_cashier_sees_critical_stock_alert_for_direct_stock_product(self):
        product = Producto.objects.create(
            nombre="Bebida con poco stock",
            precio=Decimal("2000"),
            categoria=self.category,
            cantidad_disponible=Decimal("2"),
            stock_minimo=Decimal("3"),
        )
        self.client.force_login(self.cashier)

        response = self.client.get("/catalogo/")

        self.assertContains(response, "Alerta de stock crítico")
        self.assertContains(response, "Bebida con poco stock")
        self.assertContains(response, "2 disponibles, mínimo 3")
        self.assertContains(response, 'data-bs-dismiss="alert"')
        self.assertContains(response, 'aria-label="Cerrar alerta de stock crítico"')

    def test_admin_does_not_see_sales_restriction_notice_in_catalog(self):
        self.client.force_login(self.admin)

        response = self.client.get("/catalogo/")

        self.assertNotContains(
            response,
            "La cuenta administrativa puede consultar el catálogo, pero no registrar ventas.",
        )

    def test_pos_stock_data_is_unlocalized_for_availability_filter(self):
        Producto.objects.create(
            nombre="Bebida disponible",
            precio=Decimal("2000"),
            categoria=self.category,
            cantidad_disponible=Decimal("10"),
        )
        self.client.force_login(self.cashier)

        response = self.client.get("/catalogo/")

        self.assertContains(response, 'data-stock="10.000"')

    def test_critical_stock_alert_uses_recipe_ingredient_availability(self):
        product = Producto.objects.create(
            nombre="Jugo con stock crítico",
            precio=Decimal("4000"),
            categoria=self.category,
            stock_minimo=Decimal("2"),
        )
        ingredient = Ingrediente.objects.create(
            nombre="Pulpa de fruta para alerta",
            unidad="g",
            cantidad_disponible=Decimal("500"),
        )
        ProductoIngrediente.objects.create(
            producto=product,
            ingrediente=ingredient,
            cantidad=Decimal("200"),
            unidad_cantidad="g",
        )
        self.client.force_login(self.cashier)

        response = self.client.get("/catalogo/")

        self.assertContains(response, "Jugo con stock crítico")
        self.assertContains(response, "2 disponibles, mínimo 2")

    def test_cashier_order_history_filters_current_shift_and_keeps_ownership(self):
        other_cashier = User.objects.create_user(
            username="otra_cajera",
            password="ClaveSegura123!",
        )
        older_order = Pedido.objects.create(creado_por=self.cashier)
        Pedido.objects.filter(pk=older_order.pk).update(
            creado=self.cashbox.abierta_en - timedelta(seconds=1)
        )
        current_order = Pedido.objects.create(creado_por=self.cashier)
        other_order = Pedido.objects.create(creado_por=other_cashier)
        self.client.force_login(self.cashier)

        all_orders = self.client.get("/catalogo/pedidos/?scope=todos")
        self.assertContains(all_orders, older_order.numero)
        self.assertContains(all_orders, current_order.numero)
        self.assertNotContains(all_orders, other_order.numero)

        current_shift = self.client.get("/catalogo/pedidos/?scope=turno")
        self.assertNotContains(current_shift, older_order.numero)
        self.assertContains(current_shift, current_order.numero)
        self.assertNotContains(current_shift, other_order.numero)

    def test_return_of_sealed_direct_stock_product_reenters_stock_once(self):
        product = Producto.objects.create(
            nombre="Gaseosa sellada",
            precio=Decimal("3000"),
            categoria=self.category,
            cantidad_disponible=Decimal("0"),
            devolvible=True,
        )
        order = Pedido.objects.create(
            creado_por=self.cashier,
            estado=Pedido.Estado.CONFIRMADO,
            pagado=True,
        )
        line = PedidoLinea.objects.create(
            pedido=order,
            producto=product,
            nombre_producto=product.nombre,
            precio_unitario=product.precio,
            cantidad=2,
        )
        PagoPedido.objects.create(
            pedido=order,
            caja=self.cashbox,
            registrado_por=self.cashier,
            medio=PagoPedido.Medio.EFECTIVO,
            monto=Decimal("6000"),
            monto_recibido=Decimal("6000"),
        )
        self.client.force_login(self.cashier)
        url = f"/catalogo/pedidos/{order.pk}/lineas/{line.pk}/devolver/"

        detail = self.client.get(f"/catalogo/pedidos/{order.pk}/")
        self.assertContains(detail, "Registrar devolución")
        self.assertContains(detail, "Sin usar y sellado")

        response = self.client.post(
            url,
            {"cantidad": "1", "empaque_verificado": "on"},
        )
        self.assertRedirects(response, f"/catalogo/pedidos/{order.pk}/")
        product.refresh_from_db()
        self.assertEqual(product.cantidad_disponible, Decimal("1"))
        self.assertEqual(DevolucionProducto.objects.filter(linea=line).count(), 1)
        self.assertEqual(PagoPedido.objects.filter(pedido=order).count(), 1)
        self.assertContains(
            self.client.get(f"/catalogo/pedidos/{order.pk}/"),
            "Devueltas: 1 de 2",
        )

        self.client.post(
            url,
            {"cantidad": "2", "empaque_verificado": "on"},
        )
        product.refresh_from_db()
        self.assertEqual(product.cantidad_disponible, Decimal("1"))
        self.assertEqual(DevolucionProducto.objects.filter(linea=line).count(), 1)

    def test_return_requires_explicit_sealed_package_confirmation(self):
        product = Producto.objects.create(
            nombre="Bebida abierta",
            precio=Decimal("3000"),
            categoria=self.category,
            cantidad_disponible=Decimal("0"),
            devolvible=True,
        )
        order = Pedido.objects.create(
            creado_por=self.cashier,
            estado=Pedido.Estado.CONFIRMADO,
            pagado=True,
        )
        line = PedidoLinea.objects.create(
            pedido=order,
            producto=product,
            nombre_producto=product.nombre,
            precio_unitario=product.precio,
            cantidad=1,
        )
        self.client.force_login(self.cashier)

        self.client.post(
            f"/catalogo/pedidos/{order.pk}/lineas/{line.pk}/devolver/",
            {"cantidad": "1"},
        )

        product.refresh_from_db()
        self.assertEqual(product.cantidad_disponible, Decimal("0"))
        self.assertFalse(DevolucionProducto.objects.filter(linea=line).exists())

    def test_recipe_product_cannot_be_returned_to_direct_stock(self):
        product = Producto.objects.create(
            nombre="Preparación no devolvible",
            precio=Decimal("5000"),
            categoria=self.category,
            cantidad_disponible=Decimal("0"),
            devolvible=True,
        )
        ingredient = Ingrediente.objects.create(
            nombre="Ingrediente de producto devuelto",
            unidad="g",
            cantidad_disponible=Decimal("500"),
        )
        ProductoIngrediente.objects.create(
            producto=product,
            ingrediente=ingredient,
            cantidad=Decimal("100"),
            unidad_cantidad="g",
        )
        order = Pedido.objects.create(
            creado_por=self.cashier,
            estado=Pedido.Estado.CONFIRMADO,
            pagado=True,
        )
        line = PedidoLinea.objects.create(
            pedido=order,
            producto=product,
            nombre_producto=product.nombre,
            precio_unitario=product.precio,
            cantidad=1,
            tiene_receta=True,
        )
        self.client.force_login(self.cashier)

        self.client.post(
            f"/catalogo/pedidos/{order.pk}/lineas/{line.pk}/devolver/",
            {"cantidad": "1", "empaque_verificado": "on"},
        )

        product.refresh_from_db()
        ingredient.refresh_from_db()
        self.assertEqual(product.cantidad_disponible, Decimal("0"))
        self.assertEqual(ingredient.cantidad_disponible, Decimal("500"))
        self.assertFalse(DevolucionProducto.objects.filter(linea=line).exists())

    def test_cashbox_opening_accepts_grouped_pesos_and_decimal_comma(self):
        form = CajaAperturaForm(data={"fondo_inicial": "1.234.567,89"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(
            form.cleaned_data["fondo_inicial"],
            Decimal("1234567.89"),
        )
        grouped_integer_form = CajaAperturaForm(
            data={"fondo_inicial": "1.234"}
        )
        self.assertTrue(grouped_integer_form.is_valid(), grouped_integer_form.errors)
        self.assertEqual(
            grouped_integer_form.cleaned_data["fondo_inicial"],
            Decimal("1234"),
        )

    def test_payment_form_accepts_grouped_pesos_and_decimal_comma(self):
        grouped_form = PagoPedidoForm(
            data={
                "medio": PagoPedido.Medio.EFECTIVO,
                "monto": "25.000",
            }
        )
        self.assertTrue(grouped_form.is_valid(), grouped_form.errors)
        self.assertEqual(grouped_form.cleaned_data["monto"], Decimal("25000"))

        decimal_form = PagoPedidoForm(
            data={
                "medio": PagoPedido.Medio.EFECTIVO,
                "monto": "1.234.567,89",
            }
        )
        self.assertTrue(decimal_form.is_valid(), decimal_form.errors)
        self.assertEqual(
            decimal_form.cleaned_data["monto"],
            Decimal("1234567.89"),
        )

    def test_cashier_can_open_zero_float_cashbox_and_must_resume_existing_box(self):
        self.cashbox.delete()
        response = self.client.post(
            "/accounts/login/",
            {"username": self.cashier.username, "password": "ClaveSegura123!"},
        )
        self.assertRedirects(response, "/catalogo/caja/")
        response = self.client.post(
            "/catalogo/caja/abrir/", {"fondo_inicial": "0.00"}
        )
        self.assertRedirects(response, "/catalogo/")
        caja = Caja.objects.get(cajera=self.cashier, estado=Caja.Estado.ABIERTA)
        self.assertEqual(caja.fondo_inicial, Decimal("0.00"))

        self.client.logout()
        response = self.client.post(
            "/accounts/login/",
            {"username": self.cashier.username, "password": "ClaveSegura123!"},
        )
        self.assertRedirects(response, "/catalogo/caja/")
        caja.refresh_from_db()
        self.assertTrue(caja.requiere_reanudacion)
        page = self.client.get("/catalogo/caja/")
        self.assertContains(page, "Retomar caja")
        self.client.post("/catalogo/caja/retomar/")
        caja.refresh_from_db()
        self.assertFalse(caja.requiere_reanudacion)

    def test_cashbox_is_required_for_sales_and_logout(self):
        product = Producto.objects.create(
            nombre="Agua con caja",
            precio=Decimal("3000"),
            categoria=self.category,
            cantidad_disponible=Decimal("2"),
        )
        self.client.force_login(self.cashier)
        response = self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 1}])},
        )
        order = Pedido.objects.get()
        self.assertRedirects(response, f"/catalogo/pedidos/{order.pk}/")

        response = self.client.post("/accounts/logout/")
        self.assertRedirects(response, "/catalogo/caja/")
        self.assertEqual(self.client.get("/catalogo/").status_code, 200)

        self.cashbox.delete()
        response = self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 1}])},
        )
        self.assertRedirects(response, "/catalogo/caja/")
        self.assertEqual(Pedido.objects.count(), 1)

    def test_cashier_without_box_cannot_confirm_or_take_payment(self):
        self.cashbox.delete()
        product = Producto.objects.create(
            nombre="Venta sin caja",
            precio=Decimal("4000.00"),
            categoria=self.category,
            cantidad_disponible=Decimal("3"),
        )
        order = Pedido.objects.create(creado_por=self.cashier)
        PedidoLinea.objects.create(
            pedido=order,
            producto=product,
            nombre_producto=product.nombre,
            precio_unitario=product.precio,
            cantidad=1,
        )
        self.client.force_login(self.cashier)

        response = self.client.post(f"/catalogo/pedidos/{order.pk}/confirmar/")
        self.assertRedirects(response, "/catalogo/caja/")
        order.refresh_from_db()
        product.refresh_from_db()
        self.assertEqual(order.estado, Pedido.Estado.BORRADOR)
        self.assertEqual(product.cantidad_disponible, Decimal("3"))

        order.estado = Pedido.Estado.CONFIRMADO
        order.save(update_fields=("estado",))
        response = self.client.post(
            f"/catalogo/pedidos/{order.pk}/pago/",
            {"medio": PagoPedido.Medio.EFECTIVO, "monto": "4000.00"},
        )
        self.assertRedirects(response, "/catalogo/caja/")
        self.assertFalse(order.pagos.exists())

    def test_admin_cannot_create_or_confirm_sales(self):
        product = Producto.objects.create(
            nombre="Producto administrativo",
            precio=Decimal("3000"),
            categoria=self.category,
            cantidad_disponible=Decimal("2"),
        )
        self.client.force_login(self.admin)
        response = self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 1}])},
        )
        self.assertRedirects(response, "/catalogo/")
        self.assertEqual(Pedido.objects.count(), 0)

        order = Pedido.objects.create(creado_por=self.cashier)
        PedidoLinea.objects.create(
            pedido=order,
            nombre_producto=product.nombre,
            precio_unitario=product.precio,
            cantidad=1,
        )
        response = self.client.post(f"/catalogo/pedidos/{order.pk}/confirmar/")
        self.assertRedirects(response, "/catalogo/")
        order.refresh_from_db()
        self.assertEqual(order.estado, Pedido.Estado.BORRADOR)
        self.assertFalse(order.pagado)

    def test_cashbox_close_records_method_totals_difference_and_pending_orders(self):
        self.cashbox.fondo_inicial = Decimal("10000.00")
        self.cashbox.save(update_fields=("fondo_inicial",))
        confirmed = Pedido.objects.create(
            creado_por=self.cashier,
            estado=Pedido.Estado.CONFIRMADO,
        )
        PedidoLinea.objects.create(
            pedido=confirmed,
            nombre_producto="Venta parcial",
            precio_unitario=Decimal("20000.00"),
            cantidad=1,
        )
        PagoPedido.objects.create(
            pedido=confirmed,
            caja=self.cashbox,
            registrado_por=self.cashier,
            medio=PagoPedido.Medio.EFECTIVO,
            monto=Decimal("6000.00"),
            monto_recibido=Decimal("7000.00"),
            cambio=Decimal("1000.00"),
        )
        PagoPedido.objects.create(
            pedido=confirmed,
            caja=self.cashbox,
            registrado_por=self.cashier,
            medio=PagoPedido.Medio.TARJETA,
            monto=Decimal("4000.00"),
            monto_recibido=Decimal("4000.00"),
        )
        draft = Pedido.objects.create(creado_por=self.cashier)
        PedidoLinea.objects.create(
            pedido=draft,
            nombre_producto="Pedido borrador",
            precio_unitario=Decimal("5000.00"),
            cantidad=1,
        )
        self.client.force_login(self.cashier)

        page_before_close = self.client.get("/catalogo/caja/")
        self.assertContains(page_before_close, "Pedidos pendientes del turno")
        self.assertContains(page_before_close, confirmed.numero)
        self.assertContains(page_before_close, draft.numero)
        self.assertContains(
            page_before_close,
            f'href="/catalogo/pedidos/{confirmed.pk}/">Ver detalle</a>',
        )
        self.assertContains(
            page_before_close,
            f'href="/catalogo/pedidos/{draft.pk}/">Ver detalle</a>',
        )
        self.assertContains(page_before_close, "$10.000")
        self.assertContains(page_before_close, "$5.000")

        response = self.client.post(
            "/catalogo/caja/cerrar/", {"efectivo_contado": "15500.00"}
        )

        self.assertRedirects(response, "/catalogo/caja/")
        self.cashbox.refresh_from_db()
        self.assertEqual(self.cashbox.estado, Caja.Estado.CERRADA)
        self.assertEqual(self.cashbox.efectivo_esperado, Decimal("16000.00"))
        self.assertEqual(self.cashbox.efectivo_contado, Decimal("15500.00"))
        self.assertEqual(self.cashbox.diferencia_cierre, Decimal("-500.00"))
        self.assertEqual(self.cashbox.pedidos_pendientes, 2)
        self.assertEqual(self.cashbox.saldo_pendiente, Decimal("15000.00"))
        page = self.client.get("/catalogo/caja/")
        self.assertContains(page, "Ingresos con tarjeta")

    def test_split_payment_computes_cash_change_and_marks_paid_only_when_complete(self):
        product = Producto.objects.create(
            nombre="Producto pago fraccionado",
            precio=Decimal("10000.00"),
            categoria=self.category,
            cantidad_disponible=Decimal("2"),
        )
        self.client.force_login(self.cashier)
        self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 1}])},
        )
        order = Pedido.objects.get()
        self.client.post(f"/catalogo/pedidos/{order.pk}/confirmar/")

        self.client.post(
            f"/catalogo/pedidos/{order.pk}/pago/",
            {"medio": PagoPedido.Medio.TRANSFERENCIA, "monto": "4000.00"},
        )
        order.refresh_from_db()
        self.assertFalse(order.pagado)
        self.assertEqual(order.pagos.aggregate(total=Sum("monto"))["total"], Decimal("4000.00"))

        self.client.post(
            f"/catalogo/pedidos/{order.pk}/pago/",
            {"medio": PagoPedido.Medio.EFECTIVO, "monto": "7000.00"},
        )
        order.refresh_from_db()
        cash_payment = order.pagos.get(medio=PagoPedido.Medio.EFECTIVO)
        self.assertTrue(order.pagado)
        self.assertEqual(cash_payment.monto, Decimal("6000.00"))
        self.assertEqual(cash_payment.monto_recibido, Decimal("7000.00"))
        self.assertEqual(cash_payment.cambio, Decimal("1000.00"))
        self.assertEqual(VentaProducto.objects.count(), 1)

    def test_card_payment_automatically_charges_full_outstanding_balance(self):
        product = Producto.objects.create(
            nombre="Pago total con tarjeta",
            precio=Decimal("12500.00"),
            categoria=self.category,
            cantidad_disponible=Decimal("2"),
        )
        self.client.force_login(self.cashier)
        self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 1}])},
        )
        order = Pedido.objects.get()
        self.client.post(f"/catalogo/pedidos/{order.pk}/confirmar/")

        detail = self.client.get(f"/catalogo/pedidos/{order.pk}/")
        self.assertContains(detail, 'data-outstanding="12500.00"')
        self.assertContains(detail, 'placeholder="Ej. 25.000"')
        self.assertContains(detail, 'amount.value = form.dataset.outstanding.replace(".", ",")')
        self.assertContains(detail, 'amount.disabled = isCard')
        self.assertContains(
            detail,
            "El pago con tarjeta se registra por el saldo pendiente completo.",
        )

        response = self.client.post(
            f"/catalogo/pedidos/{order.pk}/pago/",
            {"medio": PagoPedido.Medio.TARJETA},
        )

        self.assertRedirects(response, f"/catalogo/pedidos/{order.pk}/")
        order.refresh_from_db()
        payment = order.pagos.get()
        self.assertTrue(order.pagado)
        self.assertEqual(payment.monto, Decimal("12500.00"))
        self.assertEqual(payment.monto_recibido, Decimal("12500.00"))
        self.assertEqual(payment.cambio, Decimal("0.00"))

    def test_admin_credentials_authorize_or_reject_cashier_discount_request(self):
        product = Producto.objects.create(
            nombre="Producto con descuento",
            precio=Decimal("10000.00"),
            categoria=self.category,
            cantidad_disponible=Decimal("2"),
        )
        self.client.force_login(self.cashier)
        self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 1}])},
        )
        order = Pedido.objects.get()
        self.client.post(f"/catalogo/pedidos/{order.pk}/confirmar/")
        self.client.post(
            f"/catalogo/pedidos/{order.pk}/descuento/",
            {
                "porcentaje": "25",
                "decision": "aprobar",
                "admin_username": self.admin.username,
                "admin_password": "clave-incorrecta",
            },
        )
        order.refresh_from_db()
        self.assertEqual(order.descuento_porcentaje, Decimal("0.00"))
        self.assertFalse(SolicitudDescuento.objects.filter(pedido=order).exists())

        response = self.client.post(
            f"/catalogo/pedidos/{order.pk}/descuento/",
            {
                "porcentaje": "25",
                "decision": "aprobar",
                "admin_username": self.admin.username,
                "admin_password": "ClaveSegura123!",
            },
        )
        self.assertRedirects(response, f"/catalogo/pedidos/{order.pk}/")
        order.refresh_from_db()
        self.assertEqual(order.total, Decimal("7500.00"))
        self.assertEqual(order.descuento_aprobado_por, self.admin)
        self.assertEqual(
            SolicitudDescuento.objects.get(pedido=order).estado,
            SolicitudDescuento.Estado.APROBADA,
        )
        self.client.post(
            f"/catalogo/pedidos/{order.pk}/pago/",
            {"medio": PagoPedido.Medio.EFECTIVO, "monto": "8000.00"},
        )
        order.refresh_from_db()
        payment = order.pagos.get()
        self.assertTrue(order.pagado)
        self.assertEqual(payment.monto, Decimal("7500.00"))
        self.assertEqual(payment.cambio, Decimal("500.00"))

        next_product = Producto.objects.create(
            nombre="Producto descuento rechazado",
            precio=Decimal("5000.00"),
            categoria=self.category,
            cantidad_disponible=Decimal("1"),
        )
        self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": next_product.pk, "quantity": 1}])},
        )
        rejected_order = Pedido.objects.exclude(pk=order.pk).get()
        self.client.post(
            f"/catalogo/pedidos/{rejected_order.pk}/confirmar/"
        )
        self.client.post(
            f"/catalogo/pedidos/{rejected_order.pk}/descuento/",
            {
                "porcentaje": "10",
                "decision": "rechazar",
                "admin_username": self.admin.username,
                "admin_password": "ClaveSegura123!",
            },
        )
        rejected_order.refresh_from_db()
        self.assertEqual(rejected_order.descuento_porcentaje, Decimal("0.00"))
        self.assertEqual(
            rejected_order.solicitudes_descuento.get().estado,
            SolicitudDescuento.Estado.RECHAZADA,
        )

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        DEFAULT_FROM_EMAIL="FastOrder Pro <no-reply@fastorder.test>",
    )
    def test_owner_can_confirm_discount_from_email_link(self):
        self.admin.email = "dueno@fastorder.test"
        self.admin.save(update_fields=("email",))
        product = Producto.objects.create(
            nombre="Producto descuento por correo",
            precio=Decimal("10000.00"),
            categoria=self.category,
            cantidad_disponible=Decimal("2"),
        )
        self.client.force_login(self.cashier)
        self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 1}])},
        )
        order = Pedido.objects.get()
        self.client.post(f"/catalogo/pedidos/{order.pk}/confirmar/")

        response = self.client.post(
            f"/catalogo/pedidos/{order.pk}/descuento/correo/",
            {"porcentaje": "25"},
        )
        self.assertRedirects(response, f"/catalogo/pedidos/{order.pk}/")
        solicitud = SolicitudDescuento.objects.get(pedido=order)
        self.assertEqual(solicitud.estado, SolicitudDescuento.Estado.PENDIENTE)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["dueno@fastorder.test"])

        confirmation_url = next(
            line
            for line in mail.outbox[0].body.splitlines()
            if line.startswith("http://testserver")
        )
        confirmation_path = urlsplit(confirmation_url).path
        response = self.client.get(confirmation_path)
        self.assertContains(response, "Confirmar descuento")
        response = self.client.post(confirmation_path)
        self.assertContains(response, "Descuento confirmado")

        order.refresh_from_db()
        solicitud.refresh_from_db()
        self.assertEqual(order.descuento_porcentaje, Decimal("25.00"))
        self.assertEqual(order.descuento_aprobado_por, self.admin)
        self.assertEqual(solicitud.estado, SolicitudDescuento.Estado.APROBADA)

    def test_paid_order_receipt_can_be_reprinted_after_cashbox_closes(self):
        product = Producto.objects.create(
            nombre="Tiquete reimprimible",
            precio=Decimal("6500.00"),
            categoria=self.category,
            cantidad_disponible=Decimal("2"),
        )
        self.client.force_login(self.cashier)
        self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 1}])},
        )
        order = Pedido.objects.get()
        self.client.post(f"/catalogo/pedidos/{order.pk}/confirmar/")
        self.client.post(
            f"/catalogo/pedidos/{order.pk}/pago/",
            {"medio": PagoPedido.Medio.TRANSFERENCIA, "monto": "6500.00"},
        )
        receipt_url = f"/catalogo/pedidos/{order.pk}/tiquete/"

        first_print = self.client.get(receipt_url)
        self.assertEqual(first_print.status_code, 200)
        self.assertContains(first_print, "Tiquete de venta")
        self.assertContains(first_print, "Tiquete reimprimible")
        self.assertContains(first_print, "Transferencia")
        self.assertContains(first_print, self.cashier.username)
        second_print = self.client.get(receipt_url)
        self.assertEqual(second_print.status_code, 200)

        self.client.post(
            "/catalogo/caja/cerrar/", {"efectivo_contado": "0.00"}
        )
        self.assertEqual(self.client.get(receipt_url).status_code, 200)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(receipt_url).status_code, 200)

    def test_admin_can_create_product_without_image(self):
        self.client.force_login(self.admin)
        ingredient = Ingrediente.objects.create(
            nombre="Papa para producto",
            unidad="g",
            cantidad_disponible=Decimal("2500"),
        )

        response = self.client.post(
            "/catalogo/crear/",
            {
                "nombre": "Limonada",
                "precio": "4500.00",
                "categoria": self.category.pk,
                "descripcion": "Limonada natural",
                "productoingrediente_set-TOTAL_FORMS": "1",
                "productoingrediente_set-INITIAL_FORMS": "0",
                "productoingrediente_set-MIN_NUM_FORMS": "1",
                "productoingrediente_set-MAX_NUM_FORMS": "1000",
                "productoingrediente_set-0-ingrediente": ingredient.pk,
                "productoingrediente_set-0-cantidad": "500",
                "productoingrediente_set-0-unidad_cantidad": "g",
            },
        )

        self.assertRedirects(response, "/catalogo/")
        product = Producto.objects.get(nombre="Limonada")
        self.assertEqual(product.cantidad_disponible, Decimal("0.000"))
        self.assertEqual(product.stock_disponible, Decimal("5"))
        self.assertTrue(
            ProductoIngrediente.objects.filter(
                producto=product, ingrediente=ingredient, cantidad=Decimal("500")
            ).exists()
        )
        self.assertFalse(product.imagen)

    def test_admin_can_upload_product_image_to_media_storage(self):
        buffer = BytesIO()
        Image.new("RGB", (2, 2), color="green").save(buffer, format="PNG")
        image = SimpleUploadedFile(
            "limonada.png", buffer.getvalue(), content_type="image/png"
        )
        self.client.force_login(self.admin)
        ingredient = Ingrediente.objects.create(
            nombre="Base limonada",
            unidad="g",
            cantidad_disponible=Decimal("1000"),
        )

        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                response = self.client.post(
                    "/catalogo/crear/",
                    {
                        "nombre": "Limonada",
                        "precio": "4500.00",
                        "categoria": self.category.pk,
                        "descripcion": "",
                        "imagen": image,
                        "productoingrediente_set-TOTAL_FORMS": "1",
                        "productoingrediente_set-INITIAL_FORMS": "0",
                        "productoingrediente_set-MIN_NUM_FORMS": "1",
                        "productoingrediente_set-MAX_NUM_FORMS": "1000",
                        "productoingrediente_set-0-ingrediente": ingredient.pk,
                        "productoingrediente_set-0-cantidad": "100",
                        "productoingrediente_set-0-unidad_cantidad": "g",
                    },
                )
                self.assertRedirects(response, "/catalogo/")
                product = Producto.objects.get(nombre="Limonada")
                self.assertTrue(product.imagen.storage.exists(product.imagen.name))

    def test_product_cannot_be_created_without_an_inventory_recipe(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            "/catalogo/crear/",
            {
                "nombre": "Producto sin receta",
                "precio": "3000",
                "categoria": self.category.pk,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Producto.objects.filter(nombre="Producto sin receta").exists())
        self.assertContains(response, "Ingredientes de la receta")

    def test_product_form_does_not_expose_unit_or_stock_fields(self):
        self.client.force_login(self.admin)

        response = self.client.get("/catalogo/crear/")

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="unidad"')
        self.assertNotContains(response, 'name="cantidad_disponible"')
        self.assertContains(response, 'name="productoingrediente_set-0-ingrediente"')
        self.assertContains(response, "Eliminar ingrediente")

    def test_product_cannot_be_saved_when_its_only_recipe_row_is_deleted(self):
        ingredient = Ingrediente.objects.create(
            nombre="Queso para receta",
            unidad="g",
            cantidad_disponible=Decimal("500"),
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            "/catalogo/crear/",
            {
                "nombre": "Producto sin asociación",
                "precio": "6000",
                "categoria": self.category.pk,
                "productoingrediente_set-TOTAL_FORMS": "1",
                "productoingrediente_set-INITIAL_FORMS": "0",
                "productoingrediente_set-MIN_NUM_FORMS": "1",
                "productoingrediente_set-MAX_NUM_FORMS": "1000",
                "productoingrediente_set-0-ingrediente": ingredient.pk,
                "productoingrediente_set-0-cantidad": "50",
                "productoingrediente_set-0-unidad_cantidad": "g",
                "productoingrediente_set-0-DELETE": "on",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            Producto.objects.filter(nombre="Producto sin asociación").exists()
        )

    def test_incompatible_recipe_unit_has_one_validation_error(self):
        product = Producto.objects.create(
            nombre="Producto medido",
            precio=Decimal("5000"),
            categoria=self.category,
        )
        ingredient = Ingrediente.objects.create(
            nombre="Queso medido",
            unidad="g",
        )
        form = ProductoIngredienteForm(
            data={
                "ingrediente": ingredient.pk,
                "cantidad": "1",
                "unidad_cantidad": "unidad",
            },
            producto=product,
        )

        self.assertFalse(form.is_valid())
        self.assertEqual(len(form.errors["unidad_cantidad"]), 1)

    def test_admin_can_create_category_and_ingredient(self):
        self.client.force_login(self.admin)

        category_response = self.client.post(
            "/catalogo/categorias/crear/",
            {"nombre": "Postres", "descripcion": "Productos dulces"},
        )
        ingredient_response = self.client.post(
            "/catalogo/ingredientes/crear/",
            {"nombre": "Azúcar", "unidad": "kg", "cantidad_inicial": "4.500"},
        )

        self.assertRedirects(category_response, "/catalogo/categorias/")
        self.assertRedirects(ingredient_response, "/catalogo/inventario/")
        self.assertTrue(Categoria.objects.filter(nombre="Postres").exists())
        ingredient = Ingrediente.objects.get(nombre="Azúcar")
        self.assertEqual(ingredient.cantidad_disponible, Decimal("4.500"))
        self.assertTrue(
            IngresoInventario.objects.filter(
                ingrediente=ingredient, observacion="Stock inicial"
            ).exists()
        )

    def test_inventory_purchase_adds_stock_and_records_history(self):
        ingredient = Ingrediente.objects.create(
            nombre="Queso",
            unidad="kg",
            cantidad_disponible=Decimal("2.000"),
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            "/catalogo/inventario/",
            {
                "ingrediente": ingredient.pk,
                "cantidad": "500",
                "unidad": "g",
                "observacion": "Compra del día",
            },
        )

        self.assertRedirects(response, "/catalogo/inventario/")
        ingredient.refresh_from_db()
        self.assertEqual(ingredient.cantidad_disponible, Decimal("2.500"))
        ingreso = IngresoInventario.objects.get(ingrediente=ingredient)
        self.assertEqual(ingreso.registrado_por, self.admin)
        self.assertEqual(ingreso.cantidad, Decimal("500"))
        self.assertEqual(ingreso.observacion, "Compra del día")

    def test_admin_can_create_non_inventory_ingredient_without_stock(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            "/catalogo/inventario/",
            {"nombre": "Lechuga", "unidad": "g", "no_inventariable": "on"},
        )

        self.assertRedirects(response, "/catalogo/inventario/")
        ingredient = Ingrediente.objects.get(nombre="Lechuga")
        self.assertFalse(ingredient.inventariable)
        self.assertEqual(ingredient.cantidad_disponible, Decimal("0"))

    def test_cashier_cannot_access_inventory(self):
        self.client.force_login(self.cashier)

        response = self.client.get("/catalogo/inventario/")

        self.assertRedirects(response, "/catalogo/")

    def test_inventory_page_renders_entries_without_registered_user(self):
        ingredient = Ingrediente.objects.create(
            nombre="Tomate",
            unidad="kg",
            cantidad_disponible=Decimal("1.000"),
        )
        IngresoInventario.objects.create(
            ingrediente=ingredient,
            cantidad=Decimal("1.000"),
            unidad="kg",
            observacion="Stock legado",
        )
        self.client.force_login(self.admin)

        response = self.client.get("/catalogo/inventario/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Sistema")
        self.assertContains(response, "Tomate")
        self.assertContains(response, 'href="/catalogo/categorias/">Categorías</a>')
        self.assertContains(response, 'class="table table-striped table-hover align-middle text-center mb-0 inventory-table"')
        content = response.content.decode()
        self.assertLess(
            content.index('for="id_cantidad_inicial"'),
            content.index('for="id_no_inventariable"'),
        )

    def test_recipe_product_stock_is_limited_by_available_ingredients(self):
        product = Producto.objects.create(
            nombre="Hamburguesa",
            precio=Decimal("9000"),
            categoria=self.category,
            cantidad_disponible=Decimal("99"),
        )
        meat = Ingrediente.objects.create(
            nombre="Carne",
            unidad="g",
            cantidad_disponible=Decimal("1200"),
        )
        bread = Ingrediente.objects.create(
            nombre="Pan",
            unidad="unidad",
            cantidad_disponible=Decimal("3"),
        )
        ProductoIngrediente.objects.create(
            producto=product,
            ingrediente=meat,
            cantidad=Decimal("200"),
            unidad_cantidad="g",
        )
        ProductoIngrediente.objects.create(
            producto=product,
            ingrediente=bread,
            cantidad=Decimal("1"),
            unidad_cantidad="unidad",
        )

        self.assertEqual(product.stock_disponible, Decimal("3"))

    def test_product_without_recipe_keeps_manual_stock(self):
        product = Producto.objects.create(
            nombre="Agua embotellada",
            precio=Decimal("1500"),
            categoria=self.category,
            cantidad_disponible=Decimal("8"),
        )

        self.assertEqual(product.stock_disponible, Decimal("8"))

    def test_cashier_can_view_only_active_products(self):
        visible = Producto.objects.create(
            nombre="Jugo",
            precio=Decimal("3000"),
            categoria=self.category,
            cantidad_disponible=Decimal("4"),
        )
        Producto.objects.create(
            nombre="Retirado",
            precio=Decimal("1000"),
            categoria=self.category,
            activo=False,
        )
        self.client.force_login(self.cashier)

        response = self.client.get("/catalogo/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, visible.nombre)
        self.assertContains(response, 'data-price="3000.00"')
        self.assertNotContains(response, "Retirado")
        self.assertContains(response, "Mostrar venta actual")
        self.assertContains(response, 'aria-expanded="false"')
        self.assertContains(response, 'id="pos-cart" aria-label="Venta actual y carrito" hidden')

    def test_restaurant_menu_command_loads_recipes_and_is_repeatable(self):
        call_command("load_restaurant_menu", reset=True, stdout=StringIO())

        product = Producto.objects.get(
            nombre="Salchipapa sencilla pequeña amarilla"
        )
        recipe = {
            item.ingrediente.nombre: item.cantidad
            for item in ProductoIngrediente.objects.filter(producto=product).select_related(
                "ingrediente"
            )
        }
        self.assertEqual(recipe["Papa amarilla"], Decimal("200"))
        self.assertEqual(recipe["Salchicha"], Decimal("150"))
        self.assertIsNone(recipe["Salsas a elección"])
        first_product_count = Producto.objects.count()

        call_command("load_restaurant_menu", stdout=StringIO())

        self.assertEqual(Producto.objects.count(), first_product_count)
        self.assertEqual(
            Ingrediente.objects.get(nombre="Tomate").inventariable,
            False,
        )

    def test_cashier_cannot_create_products_or_categories(self):
        self.client.force_login(self.cashier)

        product_response = self.client.get("/catalogo/crear/")
        category_response = self.client.get("/catalogo/categorias/")

        self.assertRedirects(product_response, "/catalogo/")
        self.assertRedirects(category_response, "/catalogo/")

    def test_admin_retires_product_without_deleting_it(self):
        product = Producto.objects.create(
            nombre="Té",
            precio=Decimal("2500"),
            categoria=self.category,
        )
        self.client.force_login(self.admin)

        response = self.client.post(f"/catalogo/{product.pk}/retirar/")

        self.assertRedirects(response, "/catalogo/")
        product.refresh_from_db()
        self.assertFalse(product.activo)
        self.assertTrue(Producto.objects.filter(pk=product.pk).exists())

    def test_admin_can_restore_inactive_product_from_its_edit_page(self):
        product = Producto.objects.create(
            nombre="Producto retirado",
            precio=Decimal("2500"),
            categoria=self.category,
            activo=False,
        )
        self.client.force_login(self.admin)
        edit_url = f"/catalogo/{product.pk}/editar/"

        edit_response = self.client.get(edit_url)
        self.assertContains(edit_response, "Restaurar producto")

        response = self.client.post(f"/catalogo/{product.pk}/restaurar/")

        self.assertRedirects(response, edit_url)
        product.refresh_from_db()
        self.assertTrue(product.activo)
        active_edit_response = self.client.get(edit_url)
        self.assertContains(active_edit_response, "Editar producto")
        self.assertNotContains(active_edit_response, "Restaurar producto")

    def test_cashier_cannot_restore_inactive_product(self):
        product = Producto.objects.create(
            nombre="Producto retirado",
            precio=Decimal("2500"),
            categoria=self.category,
            activo=False,
        )
        self.client.force_login(self.cashier)

        response = self.client.post(f"/catalogo/{product.pk}/restaurar/")

        self.assertRedirects(response, "/catalogo/")
        product.refresh_from_db()
        self.assertFalse(product.activo)

    def test_admin_replaces_product_stock_with_counted_amount(self):
        product = Producto.objects.create(
            nombre="Agua",
            precio=Decimal("1800"),
            categoria=self.category,
            cantidad_disponible=Decimal("20"),
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            f"/catalogo/{product.pk}/stock/",
            {"cantidad_disponible": "7.250"},
        )

        self.assertRedirects(response, "/catalogo/")
        product.refresh_from_db()
        self.assertEqual(product.cantidad_disponible, Decimal("7.250"))

    def test_category_cannot_be_deleted_while_products_use_it(self):
        Producto.objects.create(
            nombre="Café",
            precio=Decimal("3000"),
            categoria=self.category,
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            f"/catalogo/categorias/{self.category.pk}/eliminar/"
        )

        self.assertRedirects(response, "/catalogo/categorias/")
        self.assertTrue(Categoria.objects.filter(pk=self.category.pk).exists())

    def test_recipe_converts_grams_to_ingredient_stock_kilograms(self):
        product = Producto.objects.create(
            nombre="Sopa",
            precio=Decimal("8000"),
            categoria=self.category,
            unidad="unidad",
        )
        ingredient = Ingrediente.objects.create(
            nombre="Harina",
            unidad="kg",
            cantidad_disponible=Decimal("10"),
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            f"/catalogo/{product.pk}/receta/",
            {
                "ingrediente": ingredient.pk,
                "cantidad": "250",
                "unidad_cantidad": "g",
            },
        )

        self.assertRedirects(response, f"/catalogo/{product.pk}/receta/")
        recipe_item = ProductoIngrediente.objects.get(
            producto=product, ingrediente=ingredient
        )
        self.assertEqual(
            recipe_item.cantidad_en_unidad_ingrediente(), Decimal("0.250")
        )

    def test_recipe_rejects_incompatible_units(self):
        product = Producto.objects.create(
            nombre="Sopa",
            precio=Decimal("8000"),
            categoria=self.category,
        )
        ingredient = Ingrediente.objects.create(
            nombre="Harina",
            unidad="kg",
            cantidad_disponible=Decimal("10"),
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            f"/catalogo/{product.pk}/receta/",
            {
                "ingrediente": ingredient.pk,
                "cantidad": "2",
                "unidad_cantidad": "l",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            ProductoIngrediente.objects.filter(
                producto=product, ingrediente=ingredient
            ).exists()
        )

    def test_admin_can_add_non_inventory_ingredient_without_quantity(self):
        product = Producto.objects.create(
            nombre="Ensalada",
            precio=Decimal("8000"),
            categoria=self.category,
        )
        ingredient = Ingrediente.objects.create(
            nombre="Tomate",
            unidad="g",
            inventariable=False,
        )
        self.client.force_login(self.admin)

        response = self.client.post(
            f"/catalogo/{product.pk}/receta/",
            {"ingrediente": ingredient.pk},
        )

        self.assertRedirects(response, f"/catalogo/{product.pk}/receta/")
        recipe_item = ProductoIngrediente.objects.get(
            producto=product, ingrediente=ingredient
        )
        self.assertIsNone(recipe_item.cantidad)
        page = self.client.get(f"/catalogo/{product.pk}/receta/")
        self.assertContains(page, "Sin información porque es un ingrediente no inventariable")

    def test_non_inventory_ingredients_do_not_limit_or_reduce_recipe_stock(self):
        product = Producto.objects.create(
            nombre="Hamburguesa con vegetales",
            precio=Decimal("13000"),
            categoria=self.category,
        )
        cheese = Ingrediente.objects.create(
            nombre="Queso",
            unidad="g",
            cantidad_disponible=Decimal("500"),
        )
        lettuce = Ingrediente.objects.create(
            nombre="Lechuga",
            unidad="g",
            inventariable=False,
        )
        ProductoIngrediente.objects.create(
            producto=product,
            ingrediente=cheese,
            cantidad=Decimal("100"),
            unidad_cantidad="g",
        )
        ProductoIngrediente.objects.create(
            producto=product,
            ingrediente=lettuce,
            cantidad=None,
            unidad_cantidad="g",
        )
        self.client.force_login(self.cashier)

        self.assertEqual(product.stock_disponible, Decimal("5"))
        response = self.client.post(
            f"/catalogo/{product.pk}/vender/", {"cantidad": "2"}
        )

        self.assertRedirects(response, "/catalogo/")
        cheese.refresh_from_db()
        self.assertEqual(cheese.cantidad_disponible, Decimal("300"))
        self.assertEqual(VentaProducto.objects.get(producto=product).cantidad, 2)

    def test_checkout_creates_draft_then_confirmation_consumes_stock(self):
        recipe_product = Producto.objects.create(
            nombre="Hamburguesa",
            precio=Decimal("13000"),
            categoria=self.category,
        )
        stock_product = Producto.objects.create(
            nombre="Jugo",
            precio=Decimal("5000"),
            categoria=self.category,
            cantidad_disponible=Decimal("5"),
        )
        cheese = Ingrediente.objects.create(
            nombre="Queso",
            unidad="g",
            cantidad_disponible=Decimal("500"),
        )
        ProductoIngrediente.objects.create(
            producto=recipe_product,
            ingrediente=cheese,
            cantidad=Decimal("100"),
            unidad_cantidad="g",
        )
        self.client.force_login(self.cashier)

        response = self.client.post(
            "/catalogo/cobrar/",
            {
                "items": json.dumps(
                    [
                        {"product_id": recipe_product.pk, "quantity": 2},
                        {"product_id": stock_product.pk, "quantity": 3},
                    ]
                )
            },
        )

        order = Pedido.objects.get()
        self.assertRedirects(response, f"/catalogo/pedidos/{order.pk}/")
        self.assertEqual(order.estado, Pedido.Estado.BORRADOR)
        self.assertEqual(order.total, Decimal("41000.00"))
        cheese.refresh_from_db()
        stock_product.refresh_from_db()
        self.assertEqual(cheese.cantidad_disponible, Decimal("500"))
        self.assertEqual(stock_product.cantidad_disponible, Decimal("5"))
        self.assertFalse(VentaProducto.objects.exists())

        response = self.client.post(f"/catalogo/pedidos/{order.pk}/confirmar/")
        self.assertRedirects(response, f"/catalogo/pedidos/{order.pk}/")
        order.refresh_from_db()
        cheese.refresh_from_db()
        stock_product.refresh_from_db()
        self.assertEqual(order.estado, Pedido.Estado.CONFIRMADO)
        self.assertEqual(cheese.cantidad_disponible, Decimal("300"))
        self.assertEqual(stock_product.cantidad_disponible, Decimal("2"))
        self.assertFalse(VentaProducto.objects.exists())

        response = self.client.post(
            f"/catalogo/pedidos/{order.pk}/pago/",
            {"medio": PagoPedido.Medio.EFECTIVO, "monto": "41000.00"},
        )
        self.assertRedirects(response, f"/catalogo/pedidos/{order.pk}/")
        order.refresh_from_db()
        self.assertTrue(order.pagado)
        self.assertEqual(VentaProducto.objects.count(), 2)

    def test_checkout_with_insufficient_stock_does_not_record_partial_sale(self):
        product = Producto.objects.create(
            nombre="Jugo",
            precio=Decimal("5000"),
            categoria=self.category,
            cantidad_disponible=Decimal("1"),
        )
        self.client.force_login(self.cashier)

        response = self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 2}])},
        )

        self.assertRedirects(response, "/catalogo/")
        self.assertFalse(Pedido.objects.exists())
        self.assertFalse(VentaProducto.objects.exists())
        product.refresh_from_db()
        self.assertEqual(product.cantidad_disponible, Decimal("1"))

    def test_cashier_catalog_provides_manual_availability_filter(self):
        unavailable = Producto.objects.create(
            nombre="Agotado",
            precio=Decimal("1000"),
            categoria=self.category,
            cantidad_disponible=Decimal("0"),
        )
        fractional_stock = Producto.objects.create(
            nombre="Existencia insuficiente",
            precio=Decimal("1500"),
            categoria=self.category,
            cantidad_disponible=Decimal("0.500"),
        )
        available = Producto.objects.create(
            nombre="Disponible",
            precio=Decimal("2000"),
            categoria=self.category,
            cantidad_disponible=Decimal("2"),
        )
        self.client.force_login(self.cashier)

        response = self.client.get("/catalogo/")

        self.assertContains(response, available.nombre)
        self.assertContains(response, unavailable.nombre)
        self.assertContains(response, fractional_stock.nombre)
        self.assertContains(response, 'data-availability="available"')
        self.assertContains(response, 'data-availability="unavailable"')
        self.assertContains(response, 'data-availability="all"')
        self.assertContains(response, 'let activeAvailability = "available"')

    def test_checkout_saves_removed_recipe_ingredient_and_consumes_only_selected(self):
        product = Producto.objects.create(
            nombre="Hamburguesa personalizada",
            precio=Decimal("12000"),
            categoria=self.category,
        )
        cheese = Ingrediente.objects.create(
            nombre="Queso para personalizar",
            unidad="g",
            cantidad_disponible=Decimal("400"),
        )
        tomato = Ingrediente.objects.create(
            nombre="Tomate para personalizar",
            unidad="g",
            cantidad_disponible=Decimal("500"),
        )
        ProductoIngrediente.objects.create(
            producto=product, ingrediente=cheese, cantidad=Decimal("100"), unidad_cantidad="g"
        )
        ProductoIngrediente.objects.create(
            producto=product, ingrediente=tomato, cantidad=Decimal("50"), unidad_cantidad="g"
        )
        self.client.force_login(self.cashier)

        response = self.client.post(
            "/catalogo/cobrar/",
            {
                "items": json.dumps(
                    [
                        {
                            "product_id": product.pk,
                            "quantity": 2,
                            "ingredient_ids": [cheese.pk],
                        }
                    ]
                )
            },
        )

        order = Pedido.objects.get()
        self.assertRedirects(response, f"/catalogo/pedidos/{order.pk}/")
        line = PedidoLinea.objects.get(pedido=order)
        self.assertEqual(
            list(
                line.ingredientes.filter(incluido=True).values_list(
                    "ingrediente_id", flat=True
                )
            ),
            [cheese.pk],
        )
        self.assertEqual(
            line.ingredientes.get(ingrediente=tomato).incluido,
            False,
        )
        self.client.post(f"/catalogo/pedidos/{order.pk}/confirmar/")
        cheese.refresh_from_db()
        tomato.refresh_from_db()
        self.assertEqual(cheese.cantidad_disponible, Decimal("200"))
        self.assertEqual(tomato.cantidad_disponible, Decimal("500"))

    def test_order_draft_can_be_cancelled_without_consuming_inventory(self):
        product = Producto.objects.create(
            nombre="Agua para pedido",
            precio=Decimal("1500"),
            categoria=self.category,
            cantidad_disponible=Decimal("4"),
        )
        self.client.force_login(self.cashier)
        self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 2}])},
        )
        order = Pedido.objects.get()

        response = self.client.post(f"/catalogo/pedidos/{order.pk}/cancelar/")

        self.assertRedirects(response, "/catalogo/pedidos/")
        order.refresh_from_db()
        product.refresh_from_db()
        self.assertEqual(order.estado, Pedido.Estado.CANCELADO)
        self.assertEqual(product.cantidad_disponible, Decimal("4"))

    def test_draft_detail_keeps_price_snapshot_and_allows_removing_a_line(self):
        product = Producto.objects.create(
            nombre="Malteada para pedido",
            precio=Decimal("6500"),
            categoria=self.category,
            cantidad_disponible=Decimal("4"),
        )
        self.client.force_login(self.cashier)
        self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 1}])},
        )
        order = Pedido.objects.get()
        line = PedidoLinea.objects.get(pedido=order)
        product.precio = Decimal("7000")
        product.save(update_fields=("precio",))

        detail = self.client.get(f"/catalogo/pedidos/{order.pk}/")
        self.assertContains(detail, "Malteada para pedido")
        self.assertContains(detail, "Confirmar pedido")
        self.assertContains(detail, "Cancelar pedido")
        self.assertContains(detail, 'data-bs-target="#order-cancel-modal"')
        self.assertContains(detail, "¿Confirmas que deseas cancelar este borrador?")
        self.assertContains(detail, "Sí, cancelar pedido")
        self.assertNotContains(detail, "onsubmit=\"return confirm('¿Cancelar este borrador?")
        self.assertNotContains(detail, "¿Confirmar este pedido?")
        self.assertEqual(line.precio_unitario, Decimal("6500"))
        self.assertEqual(order.total, Decimal("6500"))

        response = self.client.post(
            f"/catalogo/pedidos/{order.pk}/lineas/{line.pk}/eliminar/"
        )
        self.assertRedirects(response, f"/catalogo/pedidos/{order.pk}/")
        self.assertFalse(PedidoLinea.objects.filter(pk=line.pk).exists())
        self.assertEqual(order.creado_por, self.cashier)

    def test_draft_detail_can_add_product_with_customized_recipe(self):
        initial_product = Producto.objects.create(
            nombre="Bebida del borrador",
            precio=Decimal("1500"),
            categoria=self.category,
            cantidad_disponible=Decimal("4"),
        )
        recipe_product = Producto.objects.create(
            nombre="Hamburguesa agregada",
            precio=Decimal("8000"),
            categoria=self.category,
        )
        cheese = Ingrediente.objects.create(
            nombre="Queso agregado",
            unidad="g",
            cantidad_disponible=Decimal("500"),
        )
        tomato = Ingrediente.objects.create(
            nombre="Tomate agregado",
            unidad="g",
            cantidad_disponible=Decimal("500"),
        )
        ProductoIngrediente.objects.create(
            producto=recipe_product,
            ingrediente=cheese,
            cantidad=Decimal("50"),
            unidad_cantidad="g",
        )
        ProductoIngrediente.objects.create(
            producto=recipe_product,
            ingrediente=tomato,
            cantidad=Decimal("30"),
            unidad_cantidad="g",
        )
        self.client.force_login(self.cashier)
        self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": initial_product.pk, "quantity": 1}])},
        )
        order = Pedido.objects.get()
        detail_url = f"/catalogo/pedidos/{order.pk}/"

        detail = self.client.get(detail_url)
        self.assertContains(detail, "Agregar producto al pedido")
        response = self.client.post(
            f"/catalogo/pedidos/{order.pk}/lineas/agregar/",
            {
                "product_id": recipe_product.pk,
                "quantity": "2",
                f"ingredient_ids_{recipe_product.pk}": [str(cheese.pk)],
            },
        )

        self.assertRedirects(response, detail_url)
        order.refresh_from_db()
        added_line = PedidoLinea.objects.get(
            pedido=order, producto=recipe_product
        )
        self.assertEqual(added_line.cantidad, 2)
        self.assertEqual(order.total, Decimal("17500.00"))
        self.assertTrue(
            added_line.ingredientes.get(ingrediente=cheese).incluido
        )
        self.assertFalse(
            added_line.ingredientes.get(ingrediente=tomato).incluido
        )
        cheese.refresh_from_db()
        tomato.refresh_from_db()
        self.assertEqual(cheese.cantidad_disponible, Decimal("500"))
        self.assertEqual(tomato.cantidad_disponible, Decimal("500"))

    def test_adding_product_to_draft_checks_stock_with_existing_lines(self):
        product = Producto.objects.create(
            nombre="Stock para agregar",
            precio=Decimal("2000"),
            categoria=self.category,
            cantidad_disponible=Decimal("2"),
        )
        self.client.force_login(self.cashier)
        self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 1}])},
        )
        order = Pedido.objects.get()

        response = self.client.post(
            f"/catalogo/pedidos/{order.pk}/lineas/agregar/",
            {"product_id": product.pk, "quantity": "2"},
        )

        self.assertRedirects(response, f"/catalogo/pedidos/{order.pk}/")
        self.assertEqual(PedidoLinea.objects.filter(pedido=order).count(), 1)
        product.refresh_from_db()
        self.assertEqual(product.cantidad_disponible, Decimal("2"))

    def test_confirmed_order_does_not_allow_adding_products(self):
        product = Producto.objects.create(
            nombre="Producto pedido confirmado",
            precio=Decimal("2000"),
            categoria=self.category,
            cantidad_disponible=Decimal("3"),
        )
        self.client.force_login(self.cashier)
        self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 1}])},
        )
        order = Pedido.objects.get()
        self.client.post(f"/catalogo/pedidos/{order.pk}/confirmar/")

        response = self.client.post(
            f"/catalogo/pedidos/{order.pk}/lineas/agregar/",
            {"product_id": product.pk, "quantity": "1"},
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(PedidoLinea.objects.filter(pedido=order).count(), 1)

    def test_confirm_revalidates_inventory_changed_after_draft(self):
        product = Producto.objects.create(
            nombre="Jugo revalidado",
            precio=Decimal("2500"),
            categoria=self.category,
            cantidad_disponible=Decimal("3"),
        )
        self.client.force_login(self.cashier)
        self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 2}])},
        )
        order = Pedido.objects.get()
        product.cantidad_disponible = Decimal("1")
        product.save(update_fields=("cantidad_disponible",))

        response = self.client.post(f"/catalogo/pedidos/{order.pk}/confirmar/")

        self.assertRedirects(response, f"/catalogo/pedidos/{order.pk}/")
        order.refresh_from_db()
        product.refresh_from_db()
        self.assertEqual(order.estado, Pedido.Estado.BORRADOR)
        self.assertEqual(product.cantidad_disponible, Decimal("1"))

    def test_order_payment_is_required_before_ticket_preview(self):
        product = Producto.objects.create(
            nombre="Té para comanda",
            precio=Decimal("1800"),
            categoria=self.category,
            cantidad_disponible=Decimal("2"),
        )
        self.client.force_login(self.cashier)
        self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 1}])},
        )
        order = Pedido.objects.get()
        self.client.post(f"/catalogo/pedidos/{order.pk}/confirmar/")

        detail_response = self.client.get(f"/catalogo/pedidos/{order.pk}/")
        self.assertContains(detail_response, "Registrar pago o abono")
        self.assertContains(detail_response, "Medio de pago")
        self.assertContains(detail_response, "Valor recibido o pagado")

        ticket_response = self.client.get(f"/catalogo/pedidos/{order.pk}/comanda/")
        self.assertRedirects(ticket_response, f"/catalogo/pedidos/{order.pk}/")

        self.client.post(
            f"/catalogo/pedidos/{order.pk}/pago/",
            {"medio": PagoPedido.Medio.EFECTIVO, "monto": "1800.00"},
        )
        ticket_response = self.client.get(f"/catalogo/pedidos/{order.pk}/comanda/")
        self.assertEqual(ticket_response.status_code, 200)
        self.assertContains(ticket_response, "Comanda de cocina")
        self.assertNotContains(ticket_response, "Enviar a impresión")

    def test_print_status_can_be_toggled_only_after_payment(self):
        product = Producto.objects.create(
            nombre="Comanda pendiente",
            precio=Decimal("1800"),
            categoria=self.category,
            cantidad_disponible=Decimal("2"),
        )
        self.client.force_login(self.cashier)
        self.client.post(
            "/catalogo/cobrar/",
            {"items": json.dumps([{"product_id": product.pk, "quantity": 1}])},
        )
        order = Pedido.objects.get()
        detail_url = f"/catalogo/pedidos/{order.pk}/"
        print_status_url = f"/catalogo/pedidos/{order.pk}/impresion/"

        self.client.post(print_status_url)
        order.refresh_from_db()
        self.assertFalse(order.enviado_a_impresion)

        self.client.post(f"/catalogo/pedidos/{order.pk}/confirmar/")
        self.client.post(
            f"/catalogo/pedidos/{order.pk}/pago/",
            {"medio": PagoPedido.Medio.EFECTIVO, "monto": "1800.00"},
        )
        response = self.client.post(print_status_url)
        self.assertRedirects(response, detail_url)
        order.refresh_from_db()
        self.assertTrue(order.enviado_a_impresion)

        detail = self.client.get(detail_url)
        self.assertContains(detail, "Desmarcar enviada a impresión")
        self.assertContains(detail, 'data-bs-target="#print-status-modal"')
        self.assertContains(detail, "¿Confirmas que deseas quitar la marca")

        self.client.post(print_status_url)
        order.refresh_from_db()
        self.assertFalse(order.enviado_a_impresion)

    def test_paid_sales_appear_in_best_sellers_filter(self):
        product = Producto.objects.create(
            nombre="Más pedido",
            precio=Decimal("5000"),
            categoria=self.category,
            cantidad_disponible=Decimal("5"),
        )
        VentaProducto.objects.create(
            producto=product,
            nombre_producto=product.nombre,
            precio_unitario=product.precio,
            cantidad=7,
            vendido_por=self.cashier,
        )
        self.client.force_login(self.cashier)

        response = self.client.get("/catalogo/")

        self.assertContains(response, 'data-category="best-sellers"')
        self.assertContains(response, 'data-sales-count="7"')

    def test_admin_sales_report_summarizes_paid_pending_cancelled_and_products(self):
        today = timezone.localdate()
        product = Producto.objects.create(
            nombre="Jugo de reporte",
            precio=Decimal("5000"),
            categoria=self.category,
        )
        paid_order = Pedido.objects.create(
            creado_por=self.cashier,
            estado=Pedido.Estado.CONFIRMADO,
            pagado=True,
            pagado_en=timezone.now(),
        )
        PedidoLinea.objects.create(
            pedido=paid_order,
            producto=product,
            nombre_producto=product.nombre,
            precio_unitario=product.precio,
            cantidad=2,
        )
        PagoPedido.objects.create(
            pedido=paid_order,
            caja=self.cashbox,
            registrado_por=self.cashier,
            medio=PagoPedido.Medio.EFECTIVO,
            monto=Decimal("6000"),
            monto_recibido=Decimal("6000"),
        )
        PagoPedido.objects.create(
            pedido=paid_order,
            caja=self.cashbox,
            registrado_por=self.cashier,
            medio=PagoPedido.Medio.TRANSFERENCIA,
            monto=Decimal("4000"),
            monto_recibido=Decimal("4000"),
        )
        VentaProducto.objects.create(
            producto=product,
            nombre_producto=product.nombre,
            precio_unitario=product.precio,
            cantidad=2,
            vendido_por=self.cashier,
        )
        Pedido.objects.create(creado_por=self.cashier, estado=Pedido.Estado.BORRADOR)
        Pedido.objects.create(
            creado_por=self.cashier,
            estado=Pedido.Estado.CANCELADO,
        )
        self.client.force_login(self.admin)

        response = self.client.get(
            "/catalogo/reportes/ventas/",
            {
                "fecha_inicio": today.isoformat(),
                "fecha_fin": today.isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "$10.000")
        self.assertContains(response, "$6.000")
        self.assertContains(response, "$4.000")
        self.assertContains(response, "Pedidos pagados")
        self.assertContains(response, "Jugo de reporte")
        self.assertContains(response, "no generan reembolso monetario")
        self.assertEqual(response.context["reporte"]["pedidos_pagados"], 1)
        self.assertEqual(response.context["reporte"]["pedidos_pendientes"], 1)
        self.assertEqual(response.context["reporte"]["pedidos_cancelados"], 1)

    def test_cashier_cannot_access_admin_sales_report(self):
        self.client.force_login(self.cashier)

        response = self.client.get("/catalogo/reportes/ventas/")

        self.assertRedirects(response, "/catalogo/")

    def test_sales_report_rejects_reversed_date_range(self):
        today = timezone.localdate()
        self.client.force_login(self.admin)

        response = self.client.get(
            "/catalogo/reportes/ventas/",
            {
                "fecha_inicio": (today + timedelta(days=1)).isoformat(),
                "fecha_fin": today.isoformat(),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["reporte"])
        self.assertContains(response, "La fecha final debe ser igual o posterior")
