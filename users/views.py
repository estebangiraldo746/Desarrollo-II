from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
from django.http import HttpResponseForbidden

def es_admin(user):
    """Verifica si el usuario es staff (administrador)"""
    return user.is_staff

def welcome(request):
    """Welcome page that shows different content based on auth status"""
    if request.user.is_authenticated:
        return redirect('user_list')
    else:
        return render(request, 'users/welcome.html')

@login_required
@user_passes_test(es_admin)
def user_list(request):
    """Lista todos los usuarios del sistema"""
    usuarios = User.objects.all().order_by('username')
    return render(request, 'users/user_list.html', {
        'usuarios': usuarios
    })

@login_required
@user_passes_test(es_admin)
def user_create(request):
    """Crea un nuevo usuario"""
    if request.method == 'POST':
        username = request.POST.get('username')
        email = request.POST.get('email')
        password1 = request.POST.get('password1')
        password2 = request.POST.get('password2')
        first_name = request.POST.get('first_name')
        last_name = request.POST.get('last_name')
        is_staff = request.POST.get('is_staff') == 'on'
        
        # Validaciones básicas
        if password1 != password2:
            messages.error(request, 'Las contraseñas no coinciden')
        elif User.objects.filter(username=username).exists():
            messages.error(request, 'El nombre de usuario ya existe')
        elif not username or not password1:
            messages.error(request, 'Usuario y contraseña son requeridos')
        else:
            # Crear el usuario
            user = User.objects.create_user(
                username=username,
                email=email,
                password=password1,
                first_name=first_name,
                last_name=last_name,
                is_staff=is_staff
            )
            messages.success(request, f'Usuario {username} creado exitosamente')
            return redirect('user_list')
    
    return render(request, 'users/user_form.html', {
        'action': 'Crear'
    })

@login_required
@user_passes_test(es_admin)
def user_edit(request, user_id):
    """Edita un usuario existente"""
    usuario = get_object_or_404(User, pk=user_id)
    
    if request.method == 'POST':
        email = request.POST.get('email')
        first_name = request.POST.get('first_name')
        last_name = request.POST.get('last_name')
        is_staff = request.POST.get('is_staff') == 'on'
        password1 = request.POST.get('password1')
        password2 = request.POST.get('password2')
        
        # Validaciones
        if password1 and password1 != password2:
            messages.error(request, 'Las contraseñas no coinciden')
        elif not email:
            messages.error(request, 'El email es requerido')
        else:
            # Actualizar usuario
            usuario.email = email
            usuario.first_name = first_name
            usuario.last_name = last_name
            usuario.is_staff = is_staff
            
            # Cambiar contraseña si se proporcionó
            if password1:
                usuario.set_password(password1)
            
            usuario.save()
            messages.success(request, f'Usuario {usuario.username} actualizado exitosamente')
            return redirect('user_list')
    
    return render(request, 'users/user_form.html', {
        'action': 'Editar',
        'usuario': usuario
    })

@login_required
@user_passes_test(es_admin)
def user_toggle_active(request, user_id):
    """Activa o desactiva un usuario"""
    if request.method == 'POST':
        usuario = get_object_or_404(User, pk=user_id)
        
        # No permitir desactivar a uno mismo
        if usuario == request.user:
            messages.error(request, 'No puedes desactivar tu propia cuenta')
        else:
            usuario.is_active = not usuario.is_active
            usuario.save()
            
            estado = "activado" if usuario.is_active else "desactivado"
            messages.success(request, f'Usuario {usuario.username} {estado} exitosamente')
     
    return redirect('user_list')


def dashboard(request):
    """Dashboard for regular users after login"""
    return render(request, 'users/dashboard.html', {
        'user': request.user
    })