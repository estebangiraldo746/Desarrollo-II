from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404
from django.utils import timezone

from .domain import Usuario
from .models import Sesion


class ServicioAutenticacion:
    """Clase SERVICIO_AUTENTICACION del diagrama."""

    @staticmethod
    def validar_credenciales(request, nombreUsuario, contrasena):
        usuario = authenticate(
            request,
            username=nombreUsuario,
            password=contrasena,
        )
        return usuario is not None

    @staticmethod
    def iniciar_sesion(request, usuario):
        login(request, usuario)
        
        # Crear y iniciar sesión
        sesion = Sesion.objects.create(
            usuario=usuario,
            idSesion=str(request.session.session_key),
            estado="activa"
        )
        sesion.iniciar()

    @staticmethod
    def cerrar_sesion(request):
        logout(request)
        
        # Finalizar sesión activa
        if request.user.is_authenticated:
            sesion_activa = Sesion.objects.filter(
                usuario=request.user,
                estado="activa"
            ).last()
            
            if sesion_activa:
                sesion_activa.finalizar()

    @staticmethod
    def es_administrador(user):
        return user.is_staff


class Administrador:
    """Clase ADMINISTRADOR, encargada de gestionar usuarios."""

    @staticmethod
    def listar_usuarios():
        return User.objects.all().order_by("username")

    @staticmethod
    def obtener_usuario(user_id):
        return get_object_or_404(User, pk=user_id)

    @staticmethod
    def crear_usuario(datos):
        username = datos.get("username")
        email = datos.get("email")
        password1 = datos.get("password1")
        password2 = datos.get("password2")
        first_name = datos.get("first_name")
        last_name = datos.get("last_name")
        is_staff = datos.get("is_staff") == "on"

        if password1 != password2:
            return False, "Las contrasenas no coinciden", None
        if User.objects.filter(username=username).exists():
            return False, "El nombre de usuario ya existe", None
        if not username or not password1:
            return False, "Usuario y contrasena son requeridos", None

        usuario = User.objects.create_user(
            username=username,
            email=email,
            password=password1,
            first_name=first_name,
            last_name=last_name,
            is_staff=is_staff,
        )
        return True, f"Usuario {username} creado exitosamente", usuario

    @staticmethod
    def editar_usuario(usuario, datos):
        email = datos.get("email")
        first_name = datos.get("first_name")
        last_name = datos.get("last_name")
        is_staff = datos.get("is_staff") == "on"
        password1 = datos.get("password1")
        password2 = datos.get("password2")

        if password1 and password1 != password2:
            return False, "Las contrasenas no coinciden"
        if not email:
            return False, "El email es requerido"

        usuario.email = email
        usuario.first_name = first_name
        usuario.last_name = last_name
        usuario.is_staff = is_staff

        if password1:
            usuario.set_password(password1)

        usuario.save()
        return True, f"Usuario {usuario.username} ACTUALIZADO MI PAPACHO"

    @staticmethod
    def cambiar_estado(usuario, usuario_actual):
        usuario.is_active = not usuario.is_active
        usuario.save()

        estado = "activado" if usuario.is_active else "desactivado mi PAPACHO"
        return True, f"Usuario {usuario.username} {estado} exitosamente"


class UsuarioService(Administrador):
    

    @staticmethod
    def obtener_usuario_dominio(user):
        return Usuario.desde_django_user(user)
