from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.shortcuts import redirect, render

from .services import Administrador, ServicioAutenticacion


def _require_admin(request):
    if not es_admin(request.user):
        messages.error(request, "Acceso denegado: Se requieren permisos de administrador")
        return redirect("product_list")
    return None


def login_view(request):
    username = ""
    error = None
    username_invalid = False
    password_invalid = False

    if request.method == "POST":
        username = (request.POST.get("username") or "").strip()
        password = request.POST.get("password") or ""
        if ServicioAutenticacion.cuenta_bloqueada(username):
            error = "Cuenta bloqueada temporalmente por 5 minutos"
        elif not username or not password:
            username_invalid = not username
            password_invalid = not password
            error = "Usuario y contraseña son obligatorios"
        else:
            user = authenticate(request, username=username, password=password)
            if user is None:
                username_invalid = True
                password_invalid = True
                bloqueada, restantes = ServicioAutenticacion.registrar_intento_fallido(
                    username
                )

                if bloqueada:
                    error = "Cuenta bloqueada temporalmente por 5 minutos"
                else:
                    remaining = restantes
                    error = f"Usuario o contraseña incorrectos. Te quedan {remaining} intento(s)."
            else:
                ServicioAutenticacion.restablecer_intentos(username)
                login(request, user)
                if not user.is_staff:
                    caja_abierta = user.cajas.filter(estado="abierta").first()
                    if caja_abierta:
                        caja_abierta.requiere_reanudacion = True
                        caja_abierta.save(update_fields=("requiere_reanudacion",))
                    return redirect("cashbox")
                return redirect("product_list")

    return render(
        request,
        "registration/login.html",
        {
            "form": None,
            "username": username,
            "error": error,
            "username_invalid": username_invalid,
            "password_invalid": password_invalid,
        },
    )


def es_admin(user):
    """Verifica si el usuario tiene rol de administrador."""
    return ServicioAutenticacion.es_administrador(user)


@login_required
@require_POST
def logout_view(request):
    """Cierra la sesión actual y vuelve a la pantalla de inicio de sesión."""
    if not request.user.is_staff and request.user.cajas.filter(estado="abierta").exists():
        messages.error(request, "Cierra tu caja antes de cerrar sesión.")
        return redirect("cashbox")
    ServicioAutenticacion.cerrar_sesion(request)
    return redirect("login")


def welcome(request):
    """Pagina inicial segun el estado de autenticacion."""
    if request.user.is_authenticated:
        return redirect("product_list")
    return render(request, "users/welcome.html")


@login_required
def user_list(request):
    """Lista todos los usuarios del sistema."""
    admin_redirect = _require_admin(request)
    if admin_redirect:
        return admin_redirect

    usuarios = Administrador.listar_usuarios()
    return render(request, "users/user_list.html", {"usuarios": usuarios})


@login_required
def user_create(request):
    """Crea un nuevo usuario usando la clase de servicio."""
    admin_redirect = _require_admin(request)
    if admin_redirect:
        return admin_redirect

    datos = None
    rol = ""

    if request.method == "POST":
        datos = request.POST
        rol = datos.get("rol", "")
        creado, mensaje, _usuario = Administrador.crear_usuario(request.POST)

        if creado:
            messages.success(request, mensaje)
            return redirect("user_list")

        messages.error(request, mensaje)

    return render(
        request,
        "users/user_form.html",
        {
            "action": "Crear",
            "datos": datos,
            "rol": rol,
            "is_post": request.method == "POST",
        },
    )


@login_required
def user_edit(request, user_id):
    """Edita un usuario existente usando la clase de servicio."""
    admin_redirect = _require_admin(request)
    if admin_redirect:
        return admin_redirect

    usuario = Administrador.obtener_usuario(user_id)
    datos = None
    rol = "administrador" if usuario.is_staff else "cajera"

    if request.method == "POST":
        datos = request.POST
        rol = datos.get("rol", "")
        editado, mensaje = Administrador.editar_usuario(usuario, request.POST)

        if editado:
            messages.success(request, mensaje)
            return redirect("user_list")

        messages.error(request, mensaje)

    return render(
        request,
        "users/user_form.html",
        {
            "action": "Editar",
            "usuario": usuario,
            "datos": datos,
            "rol": rol,
            "is_post": request.method == "POST",
        },
    )


@login_required
@require_POST
def user_toggle_active(request, user_id):
    """Activa o desactiva un usuario usando la clase de servicio."""
    admin_redirect = _require_admin(request)
    if admin_redirect:
        return admin_redirect

    if request.method == "POST":
        usuario = Administrador.obtener_usuario(user_id)
        cambiado, mensaje = Administrador.cambiar_estado(usuario, request.user)

        if cambiado:
            messages.success(request, mensaje)
        else:
            messages.error(request, mensaje)

    return redirect("user_list")
@login_required
@require_POST
def user_delete(request, user_id):
    """Elimina un usuario del sistema."""
    admin_redirect = _require_admin(request)
    if admin_redirect:
        return admin_redirect

    usuario = Administrador.obtener_usuario(user_id)

    if request.user == usuario:
        messages.error(request, "No se puede eliminar el usuario administrador que se encuentra en uso")
        return redirect("user_list")

    eliminado, mensaje = Administrador.eliminar_usuario(usuario)
    if eliminado:
        messages.success(request, mensaje)
    else:
        messages.error(request, mensaje)

    return redirect("user_list")



