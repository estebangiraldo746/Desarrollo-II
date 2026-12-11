from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0015_devolucionproducto_producto_devolvible_and_more"),
    ]

    operations = [
        migrations.AlterField(
            model_name="solicituddescuento",
            name="autorizada_por",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="autorizaciones_descuento",
                to="auth.user",
            ),
        ),
        migrations.AlterField(
            model_name="solicituddescuento",
            name="resuelta_en",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="solicituddescuento",
            name="estado",
            field=models.CharField(
                choices=[
                    ("pendiente", "Pendiente"),
                    ("aprobada", "Aprobada"),
                    ("rechazada", "Rechazada"),
                ],
                max_length=10,
            ),
        ),
    ]
