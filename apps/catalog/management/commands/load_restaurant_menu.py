from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.catalog.models import (
    Categoria,
    Ingrediente,
    IngresoInventario,
    Producto,
    ProductoIngrediente,
    UnidadMedida,
    VentaProducto,
)


INGREDIENTES = {
    "Papa amarilla": ("g", True),
    "Papa francesa": ("g", True),
    "Salchicha": ("g", True),
    "Ripio": ("g", True),
    "Queso": ("g", True),
    "Maíz": ("g", True),
    "Tocineta": ("g", True),
    "Jamón": ("g", True),
    "Chorizo": ("g", True),
    "Carne desmechada": ("g", True),
    "Pollo desmechado": ("g", True),
    "Carne de hamburguesa": ("g", True),
    "Pan de hamburguesa (par)": ("unidad", True),
    "Huevo": ("unidad", True),
    "Aguacate": ("g", True),
    "Lechuga": ("g", False),
    "Tomate": ("g", False),
    "Cebolla": ("g", False),
    "Salsas a elección": ("unidad", False),
    "Plátano verde": ("g", True),
    "Pan de perro": ("unidad", True),
    "Ala apanada": ("unidad", True),
    "Pernil de pollo": ("unidad", True),
    "Alitas BBQ": ("g", True),
    "Costilla BBQ": ("g", True),
    "Nuggets de pollo": ("unidad", True),
    "Masa de cachapa preparada": ("g", True),
    "Mango": ("g", True),
    "Maracuyá": ("g", True),
    "Fresa": ("g", True),
    "Mora": ("g", True),
    "Guanábana": ("g", True),
    "Lulo": ("g", True),
    "Agua": ("ml", True),
    "Leche": ("ml", True),
    "Hielo": ("g", True),
    "Azúcar": ("g", True),
    "Salsa BBQ": ("unidad", False),
}


class Command(BaseCommand):
    help = "Carga el menú y las recetas confirmadas del restaurante."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Elimina los datos actuales del catálogo antes de cargar el menú.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if options["reset"]:
            self.stdout.write("Eliminando ventas y datos de prueba del catálogo...")
            VentaProducto.objects.all().delete()
            IngresoInventario.objects.all().delete()
            ProductoIngrediente.objects.all().delete()
            Producto.objects.all().delete()
            Ingrediente.objects.all().delete()
            Categoria.objects.all().delete()

        ingredientes = {}
        for nombre, (unidad, inventariable) in INGREDIENTES.items():
            ingrediente, _ = Ingrediente.objects.get_or_create(
                nombre=nombre,
                defaults={
                    "unidad": unidad,
                    "inventariable": inventariable,
                    "cantidad_disponible": Decimal("0"),
                },
            )
            ingredientes[nombre] = ingrediente

        productos = []

        def add_product(nombre, categoria_nombre, precio, recipe, descripcion=""):
            categoria, _ = Categoria.objects.get_or_create(nombre=categoria_nombre)
            producto = Producto.objects.filter(
                nombre=nombre, categoria=categoria
            ).first()
            if producto is None:
                producto = Producto.objects.create(
                    nombre=nombre,
                    precio=Decimal(str(precio)),
                    categoria=categoria,
                    descripcion=descripcion,
                    unidad=UnidadMedida.UNIDAD,
                )
            for ingrediente_nombre, cantidad in recipe.items():
                ingrediente = ingredientes[ingrediente_nombre]
                unidad = ingrediente.unidad
                ProductoIngrediente.objects.get_or_create(
                    producto=producto,
                    ingrediente=ingrediente,
                    defaults={
                        "cantidad": (
                            Decimal(str(cantidad)) if cantidad is not None else None
                        ),
                        "unidad_cantidad": unidad,
                    },
                )
            productos.append(producto)

        def sauce_recipe():
            return {"Salsas a elección": None}

        potato_names = ("Papa amarilla", "Papa francesa")
        sizes = ("Pequeña", "Grande", "Extra grande")
        potato_amounts = (200, 330, 500)
        sausage_amounts = (150, 200, 300)
        portions = {
            "Ripio": (40, 40, 80),
            "Queso": (25, 50, 100),
            "Maíz": (50, 100, 150),
            "Tocineta": (40, 80, 120),
            "Jamón": (15, 60, 90),
            "Chorizo": (60, 120, 240),
            "Carne desmechada": (50, 100, 200),
            "Pollo desmechado": (50, 100, 200),
        }
        salchipapa_variants = [
            ("Sencilla", ((7000, 8000, 12000), (8000, 9000, 15000)), ()),
            ("Con ripio", ((8000, 9000, 14000), (9000, 10000, 17000)), ("Ripio",)),
            ("Con queso", ((8000, 10000, 16000), (9000, 11000, 19000)), ("Queso",)),
            ("Con queso y ripio", ((9000, 11000, 18000), (10000, 12000, 21000)), ("Queso", "Ripio")),
            ("Con queso y maíz", ((9000, 12000, 20000), (10000, 13000, 23000)), ("Queso", "Maíz")),
            ("Con queso y tocineta", ((11000, 16000, 25000), (12000, 17000, 28000)), ("Queso", "Tocineta")),
            ("Con queso y jamón", ((10000, 14000, 22000), (11000, 15000, 25000)), ("Queso", "Jamón")),
            ("Con queso y chorizo", ((10000, 14000, 24000), (11000, 15000, 27000)), ("Queso", "Chorizo")),
            ("Con queso, carne y pollo", ((15000, 17000, 30000), (16000, 18000, 33000)), ("Queso", "Carne desmechada", "Pollo desmechado")),
            ("Con queso y pollo", ((11000, 16000, 28000), (12000, 17000, 31000)), ("Queso", "Pollo desmechado")),
            ("Con queso y carne", ((12000, 18000, 32000), (13000, 19000, 35000)), ("Queso", "Carne desmechada")),
            ("Con guiso", ((11000, 16000, 26000), (12000, 17000, 29000)), ("Queso", "Jamón", "Cebolla")),
        ]
        for variant_name, prices_by_potato, extras in salchipapa_variants:
            for potato_index, potato_name in enumerate(potato_names):
                for size_index, size_name in enumerate(sizes):
                    recipe = sauce_recipe()
                    recipe.update(
                        {
                            potato_name: potato_amounts[size_index],
                            "Salchicha": sausage_amounts[size_index],
                        }
                    )
                    for ingredient_name in extras:
                        amount = portions.get(ingredient_name)
                        if amount is not None:
                            recipe[ingredient_name] = amount[size_index]
                        elif ingredient_name == "Cebolla":
                            recipe[ingredient_name] = None
                    product_name = f"Salchipapa {variant_name.lower()} {size_name.lower()} {potato_name.lower().replace('papa ', '')}"
                    add_product(
                        product_name,
                        "Salchipapas",
                        prices_by_potato[potato_index][size_index],
                        recipe,
                    )

        for potato_index, potato_name in enumerate(potato_names):
            recipe = sauce_recipe()
            recipe.update(
                {
                    potato_name: 330,
                    "Salchicha": 200,
                    "Cebolla": None,
                    "Queso": 50,
                    "Jamón": 60,
                    "Tocineta": 80,
                    "Carne de hamburguesa": 100,
                    "Ripio": 40,
                }
            )
            add_product(
                f"Salchipapa SalchiBurguer grande {potato_name.lower().replace('papa ', '')}",
                "Salchipapas",
                (19000, 20000)[potato_index],
                recipe,
            )
            ribs_recipe = sauce_recipe()
            ribs_recipe.update(
                {
                    potato_name: 330,
                    "Salchicha": 200,
                    "Queso": 50,
                    "Maíz": 100,
                    "Costilla BBQ": 350,
                }
            )
            add_product(
                f"Salchipapa SalchiCostilla grande {potato_name.lower().replace('papa ', '')}",
                "Salchipapas",
                (19000, 21000)[potato_index],
                ribs_recipe,
            )

        burger_recipes = {
            "Normal": {"Jamón": 15, "Queso": 25, "Carne de hamburguesa": 100, "Ripio": 40},
            "Especial": {"Jamón": 30, "Queso": 50, "Carne de hamburguesa": 100, "Ripio": 40},
            "Súper especial": {"Jamón": 30, "Queso": 50, "Carne de hamburguesa": 100, "Ripio": 40, "Tocineta": 40},
            "Súper venezolana": {"Jamón": 30, "Queso": 50, "Carne de hamburguesa": 100, "Ripio": 40, "Tocineta": 40, "Huevo": 1, "Aguacate": 30},
            "Doble carne": {"Jamón": 30, "Queso": 50, "Carne de hamburguesa": 200, "Ripio": 40, "Tocineta": 40},
        }
        burger_prices = {"Normal": 13000, "Especial": 15000, "Súper especial": 17000, "Súper venezolana": 20000, "Doble carne": 22000}
        for name, recipe in burger_recipes.items():
            full_recipe = sauce_recipe()
            full_recipe.update(
                {
                    "Pan de hamburguesa (par)": 1,
                    "Papa francesa": 200,
                    "Lechuga": None,
                    "Tomate": None,
                    "Cebolla": None,
                    **recipe,
                }
            )
            add_product(f"Hamburguesa {name.lower()}", "Hamburguesas", burger_prices[name], full_recipe)

        smashed_variants = [
            ("Normal", 8000, False, False),
            ("Especial", 10000, True, False),
            ("Súper especial", 12000, True, True),
        ]
        for name, price, bacon, chicken in smashed_variants:
            recipe = sauce_recipe()
            recipe.update(
                {
                    "Pan de hamburguesa (par)": 1,
                    "Lechuga": None,
                    "Tomate": None,
                    "Jamón": 30,
                    "Queso": 50,
                }
            )
            if bacon:
                recipe["Tocineta"] = 40
            if chicken:
                recipe["Pollo desmechado"] = 50
            add_product(f"Aplastado {name.lower()}", "Aplastados", price, recipe)
            fries_recipe = dict(recipe)
            fries_recipe["Papa francesa"] = 200
            add_product(
                f"Aplastado {name.lower()} con papas",
                "Aplastados",
                price + 3000,
                fries_recipe,
            )

        patacon_recipe = sauce_recipe()
        patacon_recipe.update(
            {
                "Plátano verde": 200,
                "Lechuga": None,
                "Tomate": None,
                "Jamón": 30,
                "Queso": 50,
                "Tocineta": 40,
                "Carne desmechada": 50,
            }
        )
        add_product("Patacón", "Patacones", 13000, patacon_recipe)
        patacon_fries_recipe = dict(patacon_recipe)
        patacon_fries_recipe["Papa francesa"] = 200
        add_product("Patacón con papas", "Patacones", 16000, patacon_fries_recipe)

        hotdog_recipe = sauce_recipe()
        hotdog_recipe.update(
            {
                "Pan de perro": 1,
                "Salchicha": 60,
                "Jamón": 15,
                "Queso": 25,
                "Tocineta": 40,
                "Cebolla": None,
                "Ripio": 40,
            }
        )
        add_product("Perro caliente", "Perros calientes", 12000, hotdog_recipe)

        for count, price, fries in ((8, 10000, 200), (20, 18000, 300)):
            recipe = {"Nuggets de pollo": count, "Papa francesa": fries}
            add_product(f"Nuggets {count} unidades con papa", "Nuggets", price, recipe)

        for potato_name, price in (("Papa amarilla", 12000), ("Papa francesa", 14000)):
            add_product(
                f"Alipapa {potato_name.lower().replace('papa ', '')}",
                "Pollo apanado",
                price,
                {"Ala apanada": 1, potato_name: 300},
            )
        for potato_name, price in (("Papa amarilla", 17000), ("Papa francesa", 18000)):
            add_product(
                f"Salchiala {potato_name.lower().replace('papa ', '')}",
                "Pollo apanado",
                price,
                {"Ala apanada": 1, potato_name: 330, "Salchicha": 200},
            )
            pernil_price = 12000 if potato_name == "Papa amarilla" else 14000
            add_product(
                f"Pernil con papa {potato_name.lower().replace('papa ', '')}",
                "Pollo apanado",
                pernil_price,
                {"Pernil de pollo": 1, potato_name: 300},
            )
            add_product(
                f"Alitas BBQ con papa {potato_name.lower().replace('papa ', '')}",
                "BBQ",
                (13000, 15000)[potato_name == "Papa francesa"],
                {"Alitas BBQ": 450, potato_name: 300, "Salsa BBQ": None},
            )
            add_product(
                f"Costillas BBQ con papa {potato_name.lower().replace('papa ', '')}",
                "BBQ",
                (14000, 16000)[potato_name == "Papa francesa"],
                {"Costilla BBQ": 350, potato_name: 300, "Salsa BBQ": None},
            )

        cachapa_variants = [
            ("Queso", 8000, {}),
            ("Queso jamón", 12000, {"Jamón": 15}),
            ("Queso tocineta", 12000, {"Tocineta": 40}),
            ("Queso pollo", 14000, {"Pollo desmechado": 50}),
            ("Queso carne", 16000, {"Carne desmechada": 50}),
            ("Queso carne y pollo", 15000, {"Carne desmechada": 50, "Pollo desmechado": 50}),
        ]
        for name, price, extras in cachapa_variants:
            recipe = {"Masa de cachapa preparada": 350, "Queso": 120}
            recipe.update(extras)
            add_product(f"Cachapa {name.lower()}", "Cachapas", price, recipe)

        add_product(
            "Porción de pizza de jamón y queso",
            "Pizza y adiciones",
            5000,
            {"Jamón": Decimal("31.250"), "Queso": Decimal("66.667")},
            "Disponible viernes, sábados, domingos y festivos.",
        )
        for name, price, ingredient_name, amount in (
            ("Adición de maíz", 1000, "Maíz", 50),
            ("Adición de tocineta", 3000, "Tocineta", 40),
            ("Adición de carne", 4000, "Carne desmechada", 50),
            ("Adición de pollo", 3000, "Pollo desmechado", 50),
        ):
            add_product(name, "Pizza y adiciones", price, {ingredient_name: amount})

        fruit_names = ("Mango", "Maracuyá", "Fresa", "Mora", "Guanábana", "Lulo")
        for fruit in fruit_names:
            for liquid, price in (("Agua", 5000), ("Leche", 6000)):
                recipe = {
                    fruit: 125,
                    liquid: 237,
                    "Hielo": 70,
                    "Azúcar": 20,
                }
                add_product(
                    f"Jugo natural de {fruit.lower()} en {liquid.lower()}",
                    "Jugos naturales",
                    price,
                    recipe,
                    "Vaso de 16 oz.",
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"Menú cargado: {len(productos)} productos y "
                f"{Ingrediente.objects.count()} ingredientes. "
                "Las existencias iniciales quedan en cero."
            )
        )
        self.stdout.write(
            "No cargué aún salchipapas especiales familiares, porción de papas, "
            "salchipernil ni perro con papas: faltan cantidades confirmadas."
        )
