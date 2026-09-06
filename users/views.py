from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.shortcuts import redirect, render

from .services import Administrador, ServicioAutenticacion, UsuarioService


def es_admin(user):
    """Verifica si el usuario tiene rol de administrador."""
    return ServicioAutenticacion.es_administrador(user)


def welcome(request):
    """Pagina inicial segun el estado de autenticacion."""
    if request.user.is_authenticated:
        return redirect("user_list")
    return render(request, "users/welcome.html")


@login_required
@user_passes_test(es_admin)
def user_list(request):
    """Lista todos los usuarios del sistema."""
    usuarios = Administrador.listar_usuarios()
    return render(request, "users/user_list.html", {"usuarios": usuarios})


@login_required
@user_passes_test(es_admin)
def user_create(request):
    """Crea un nuevo usuario usando la clase de servicio."""
    datos = None

    if request.method == "POST":
        datos = request.POST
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
            "is_post": request.method == "POST",
        },
    )


@login_required
@user_passes_test(es_admin)
def user_edit(request, user_id):
    """Edita un usuario existente usando la clase de servicio."""
    usuario = Administrador.obtener_usuario(user_id)
    datos = None

    if request.method == "POST":
        datos = request.POST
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
            "is_post": request.method == "POST",
        },
    )


@login_required
@user_passes_test(es_admin)
def user_toggle_active(request, user_id):
    """Activa o desactiva un usuario usando la clase de servicio."""
    if request.method == "POST":
        usuario = Administrador.obtener_usuario(user_id)
        cambiado, mensaje = Administrador.cambiar_estado(usuario, request.user)

        if cambiado:
            messages.success(request, mensaje)
        else:
            messages.error(request, mensaje)

    return redirect("user_list")


@login_required
def dashboard(request):
    """Dashboard para usuarios autenticados."""
    return render(
        request,
        "users/dashboard.html",
        {
            "user": request.user,
            "usuario_dominio": UsuarioService.obtener_usuario_dominio(request.user),
        },
    )
