
from django.contrib import admin
from django.urls import path, include
from users import views as users_views

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', users_views.welcome, name='welcome'),  # Welcome page
    path('users/', include('users.urls')),  # Custom user management URLs (includes our custom logout)
    path('accounts/', include('django.contrib.auth.urls')),  # Auth URLs (login, logout, password reset, etc.)
]
