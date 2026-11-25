from io import BytesIO, StringIO
import json
from tempfile import TemporaryDirectory
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image

from .forms import ProductoIngredienteForm
from .models import (
    Categoria,
    Ingrediente,
    IngresoInventario,
    Pedido,
    PedidoLinea,
    Producto,
    ProductoIngrediente,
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

        response = self.client.post(f"/catalogo/pedidos/{order.pk}/pago/")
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
        self.assertContains(detail_response, "Registrar pago recibido")
        self.assertContains(detail_response, 'data-bs-target="#payment-confirm-modal"')
        self.assertContains(detail_response, "¿Confirmas que recibiste el pago de este pedido?")
        self.assertContains(detail_response, "Sí, registrar pago")
        self.assertNotContains(detail_response, "onsubmit=\"return confirm('Confirma que recibiste el pago")

        ticket_response = self.client.get(f"/catalogo/pedidos/{order.pk}/comanda/")
        self.assertRedirects(ticket_response, f"/catalogo/pedidos/{order.pk}/")

        self.client.post(f"/catalogo/pedidos/{order.pk}/pago/")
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
        self.client.post(f"/catalogo/pedidos/{order.pk}/pago/")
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
