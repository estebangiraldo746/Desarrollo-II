from decimal import Decimal

from django.db import migrations


def record_existing_ingredient_stock(apps, schema_editor):
    Ingrediente = apps.get_model("catalog", "Ingrediente")
    IngresoInventario = apps.get_model("catalog", "IngresoInventario")
    database = schema_editor.connection.alias

    for ingrediente in Ingrediente.objects.using(database).all().iterator():
        cantidad = ingrediente.cantidad_disponible
        if cantidad and cantidad > Decimal("0"):
            IngresoInventario.objects.using(database).create(
                ingrediente_id=ingrediente.pk,
                cantidad=cantidad,
                unidad=ingrediente.unidad,
                observacion="Saldo existente al iniciar el historial de inventario",
            )


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0002_ingresoinventario"),
    ]

    operations = [
        migrations.RunPython(
            record_existing_ingredient_stock,
            reverse_code=migrations.RunPython.noop,
        ),
    ]
