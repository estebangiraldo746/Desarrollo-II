from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone


class Sesion(models.Model):
    """Representa la clase SESION del diagrama."""

    usuario = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sesiones")
    idSesion = models.CharField(max_length=100, unique=True)
    fechaInicio = models.DateTimeField(auto_now_add=True)
    fechaFin = models.DateTimeField(null=True, blank=True)
    estado = models.CharField(
        max_length=20,
        default="activa",
        choices=[
            ("activa", "Activa"),
            ("finalizada", "Finalizada"),
        ],
    )

    def iniciar(self):
        self.estado = "activa"
        self.fechaFin = None
        self.save()

    def finalizar(self):
        self.fechaFin = timezone.now()
        self.estado = "finalizada"
        self.save()

