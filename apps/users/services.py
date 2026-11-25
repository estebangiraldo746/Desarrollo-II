from datetime import timedelta

from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from .domain import Usuario
from .models import EstadoIntentosInicioSesion, Sesion


class ServicioAutenticacion:
    """Clase SERVICIO_AUTENTICACION del diagrama."""

    MAX_INTENTOS_FALLIDOS = 5
    MINUTOS_BLOQUEO = 5

    @staticmethod
    def _normalizar_username(username):
        return (username or "").strip().lower()

    @classmethod
    def cuenta_bloqueada(cls, username):
        estado = EstadoIntentosInicioSesion.objects.filter(
            username=cls._normalizar_username(username)
        ).first()

        if not estado or not estado.bloqueado_hasta:
            return False

        if estado.bloqueado_hasta > timezone.now():
            return True

        estado.intentos_fallidos = 0
        estado.bloqueado_hasta = None
        estado.save(update_fields=["intentos_fallidos", "bloqueado_hasta"])
        return False

    @classmethod
    def registrar_intento_fallido(cls, username):
        username_normalizado = cls._normalizar_username(username)
        estado, _ = EstadoIntentosInicioSesion.objects.get_or_create(
            username=username_normalizado
        )
        estado.intentos_fallidos += 1

        if estado.intentos_fallidos >= cls.MAX_INTENTOS_FALLIDOS:
            estado.bloqueado_hasta = timezone.now() + timedelta(
                minutes=cls.MINUTOS_BLOQUEO
            )
            estado.save(update_fields=["intentos_fallidos", "bloqueado_hasta"])
            return True, 0

        estado.save(update_fields=["intentos_fallidos"])
        return False, cls.MAX_INTENTOS_FALLIDOS - estado.intentos_fallidos

    @classmethod
    def restablecer_intentos(cls, username):
        EstadoIntentosInicioSesion.objects.filter(
            username=cls._normalizar_username(username)
        ).delete()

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
        usuario = request.user
        
        # Finalizar sesión activa
        if usuario.is_authenticated:
            sesion_activa = Sesion.objects.filter(
                usuario=usuario,
                estado="activa"
            ).last()
            
            if sesion_activa:
                sesion_activa.finalizar()

        logout(request)

    @staticmethod
    def es_administrador(user):
        return user.is_authenticated and user.is_staff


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
        username = (datos.get("username") or "").strip()
        email = (datos.get("email") or "").strip()
        first_name = (datos.get("first_name") or "").strip()
        last_name = (datos.get("last_name") or "").strip()
        password1 = datos.get("password1") or ""
        password2 = datos.get("password2") or ""
        rol = datos.get("rol")

        if not all([username, email, first_name, last_name, password1, password2, rol]):
            return False, "Completa todos los campos obligatorios", None
        if rol not in {"administrador", "cajera"}:
            return False, "Selecciona un rol valido", None
        if password1 != password2:
            return False, "Las contrasenas no coinciden", None
        if User.objects.filter(username__iexact=username).exists():
            return False, "El nombre de usuario ya se encuentra registrado", None

        try:
            validate_email(email)
            usuario = User(
                username=username,
                email=email,
                first_name=first_name,
                last_name=last_name,
            )
            validate_password(password1, user=usuario)
        except ValidationError as error:
            return False, error.messages[0], None

        try:
            with transaction.atomic():
                usuario = User.objects.create_user(
                    username=username,
                    email=email,
                    password=password1,
                    first_name=first_name,
                    last_name=last_name,
                    is_staff=rol == "administrador",
                )
        except IntegrityError:
            return False, "El nombre de usuario ya se encuentra registrado", None

        return True, f"Usuario {username} creado exitosamente", usuario

    @staticmethod
    def editar_usuario(usuario, datos):
        email = (datos.get("email") or "").strip()
        first_name = (datos.get("first_name") or "").strip()
        last_name = (datos.get("last_name") or "").strip()
        rol = datos.get("rol")
        password1 = datos.get("password1") or ""
        password2 = datos.get("password2") or ""

        if not all([email, first_name, last_name, rol]):
            return False, "Completa todos los campos obligatorios"
        if rol not in {"administrador", "cajera"}:
            return False, "Selecciona un rol valido"
        if password1 != password2:
            return False, "Las contrasenas no coinciden"

        try:
            validate_email(email)
            usuario_para_validar = User(
                username=usuario.username,
                email=email,
                first_name=first_name,
                last_name=last_name,
            )
            if password1:
                validate_password(password1, user=usuario_para_validar)
        except ValidationError as error:
            return False, error.messages[0]

        usuario.email = email
        usuario.first_name = first_name
        usuario.last_name = last_name
        usuario.is_staff = rol == "administrador"

        if password1:
            usuario.set_password(password1)

        usuario.save()
        return True, f"Usuario {usuario.username} actualizado exitosamente"

    @staticmethod
    def cambiar_estado(usuario, usuario_actual):
        usuario.is_active = not usuario.is_active
        usuario.save()

        estado = "activado" if usuario.is_active else "desactivado mi PAPACHO"
        return True, f"Usuario {usuario.username} {estado} exitosamente"

    @staticmethod
    def eliminar_usuario(usuario):
        username = usuario.username
        usuario.delete()
        return True, f"Usuario {username} eliminado exitosamente"


class UsuarioService(Administrador):
    

    @staticmethod
    def obtener_usuario_dominio(user):
        return Usuario.desde_django_user(user)
