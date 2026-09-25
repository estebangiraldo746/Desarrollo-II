from django.urls import path
from . import views

urlpatterns = [
    path('', views.user_list, name='user_list'),
    path('crear/', views.user_create, name='user_create'),
    path('editar/<int:user_id>/', views.user_edit, name='user_edit'),
    path('toggle/<int:user_id>/', views.user_toggle_active, name='user_toggle_active'),
    path('eliminar/<int:user_id>/', views.user_delete, name='user_delete'),
    path('dashboard/', views.dashboard, name='dashboard'),
]