
from django.contrib import admin
from django.conf import settings
from django.conf.urls.static import static
from django.urls import path, include
from apps.catalog import views as catalog_views
from apps.users import views as users_views

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', users_views.welcome, name='welcome'),  # Welcome page
    path('users/', include('apps.users.urls')),  # Custom user management URLs (includes our custom logout)
    path('catalogo/', include('apps.catalog.urls')),
    path('d/<str:token>/', catalog_views.order_discount_email_confirm,
         name='order_discount_email_confirm_short'),
    path('accounts/login/', users_views.login_view, name='login'),
    path('accounts/logout/', users_views.logout_view, name='logout'),
    path('accounts/', include('django.contrib.auth.urls')),  # Auth URLs (logout, password reset, etc.)
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
