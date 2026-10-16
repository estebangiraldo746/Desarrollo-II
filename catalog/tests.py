from io import BytesIO
from tempfile import TemporaryDirectory
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image

from .models import (
    Categoria,
    Ingrediente,
    IngresoInventario,
    Producto,
    ProductoIngrediente,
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

        response = self.client.post(
            "/catalogo/crear/",
            {
                "nombre": "Limonada",
                "precio": "4500.00",
                "categoria": self.category.pk,
                "descripcion": "Limonada natural",
                "unidad": "unidad",
                "cantidad_disponible": "12.500",
            },
        )

        self.assertRedirects(response, "/catalogo/")
        product = Producto.objects.get(nombre="Limonada")
        self.assertEqual(product.cantidad_disponible, Decimal("12.500"))
        self.assertFalse(product.imagen)

    def test_admin_can_upload_product_image_to_media_storage(self):
        buffer = BytesIO()
        Image.new("RGB", (2, 2), color="green").save(buffer, format="PNG")
        image = SimpleUploadedFile(
            "limonada.png", buffer.getvalue(), content_type="image/png"
        )
        self.client.force_login(self.admin)

        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                response = self.client.post(
                    "/catalogo/crear/",
                    {
                        "nombre": "Limonada",
                        "precio": "4500.00",
                        "categoria": self.category.pk,
                        "descripcion": "",
                        "unidad": "unidad",
                        "cantidad_disponible": "1",
                        "imagen": image,
                    },
                )
                self.assertRedirects(response, "/catalogo/")
                product = Producto.objects.get(nombre="Limonada")
                self.assertTrue(product.imagen.storage.exists(product.imagen.name))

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
        self.assertNotContains(response, "Retirado")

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
