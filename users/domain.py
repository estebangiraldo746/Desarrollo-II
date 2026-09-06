from dataclasses import dataclass


@dataclass(frozen=True)
class Usuario:
    """Representa la clase USUARIO del diagrama usando el User de Django."""

    idUsuario: int
    nombre: str
    nombreUsuario: str
    contrasena: str
    estado: bool
    rol: int

    @classmethod
    def desde_django_user(cls, user):
        return cls(
            idUsuario=user.id,
            nombre=user.get_full_name() or user.username,
            nombreUsuario=user.username,
            contrasena=user.password,
            estado=user.is_active,
            rol=1 if user.is_staff else 2,
        )

    def es_administrador(self):
        return self.rol == 1
