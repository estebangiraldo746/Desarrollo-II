from django.contrib.auth.models import User
from django.test import Client, TestCase


class Sprint1AuthTests(TestCase):
    def test_valid_admin_login_redirects_to_dashboard(self):
        User.objects.create_user(
            username='admin',
            password='123456',
            is_staff=True,
        )

        response = self.client.post(
            '/accounts/login/',
            {'username': 'admin', 'password': '123456'},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertRedirects(response, '/users/dashboard/')

    def test_invalid_login_shows_error_message(self):
        response = self.client.post(
            '/accounts/login/',
            {'username': 'noexiste', 'password': '123456'},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Usuario o contraseña incorrectos')

    def test_blank_login_fields_show_required_error(self):
        response = self.client.post(
            '/accounts/login/',
            {'username': '', 'password': ''},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Usuario y contraseña son obligatorios')

    def test_user_is_locked_after_five_failed_attempts(self):
        User.objects.create_user(username='admin', password='123456', is_staff=True)

        for _ in range(5):
            self.client.post(
                '/accounts/login/',
                {'username': 'admin', 'password': 'wrongpass'},
                follow=True,
            )

        response = self.client.post(
            '/accounts/login/',
            {'username': 'admin', 'password': 'wrongpass'},
            follow=True,
        )

        self.assertContains(response, 'Cuenta bloqueada temporalmente por 5 minutos')

    def test_locked_account_cannot_sign_in_from_another_browser(self):
        User.objects.create_user(username='admin', password='123456', is_staff=True)

        for _ in range(5):
            self.client.post(
                '/accounts/login/',
                {'username': 'admin', 'password': 'wrongpass'},
            )

        other_browser = Client()
        response = other_browser.post(
            '/accounts/login/',
            {'username': 'admin', 'password': '123456'},
        )

        self.assertContains(response, 'Cuenta bloqueada temporalmente por 5 minutos')

    def test_non_admin_cannot_access_admin_views(self):
        cajero = User.objects.create_user(
            username='cajero',
            password='123456',
            is_staff=False,
        )
        self.client.force_login(cajero)

        response = self.client.get('/users/', follow=True)

        self.assertContains(response, 'Acceso denegado: Se requieren permisos de administrador')

    def test_non_admin_cannot_create_users(self):
        cajero = User.objects.create_user(
            username='cajero',
            password='123456',
            is_staff=False,
        )
        self.client.force_login(cajero)

        response = self.client.post(
            '/users/crear/',
            {
                'username': 'usuario_no_autorizado',
                'email': 'noautorizado@test.com',
                'first_name': 'Usuario',
                'last_name': 'Prueba',
                'password1': 'ClaveSegura123!',
                'password2': 'ClaveSegura123!',
                'rol': 'cajera',
            },
            follow=True,
        )

        self.assertContains(response, 'Acceso denegado: Se requieren permisos de administrador')
        self.assertFalse(User.objects.filter(username='usuario_no_autorizado').exists())

    def test_admin_can_create_user_without_duplicate_username(self):
        admin = User.objects.create_user(
            username='admin',
            password='123456',
            is_staff=True,
        )
        self.client.force_login(admin)

        response = self.client.post(
            '/users/crear/',
            {
                'username': 'cajero1',
                'email': 'cajero@test.com',
                'first_name': 'Carlos',
                'last_name': 'García',
                'password1': 'mipass123',
                'password2': 'mipass123',
                'rol': 'cajera',
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        usuario = User.objects.get(username='cajero1')
        self.assertFalse(usuario.is_staff)
        self.assertTrue(usuario.check_password('mipass123'))

    def test_duplicate_username_is_rejected(self):
        admin = User.objects.create_user(
            username='admin',
            password='123456',
            is_staff=True,
        )
        User.objects.create_user(username='cajero1', password='123456')
        self.client.force_login(admin)

        response = self.client.post(
            '/users/crear/',
            {
                'username': 'cajero1',
                'email': 'otro@test.com',
                'first_name': 'Ana',
                'last_name': 'Pérez',
                'password1': 'mipass123',
                'password2': 'mipass123',
                'rol': 'cajera',
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'El nombre de usuario ya se encuentra registrado')

    def test_admin_can_edit_user_data_role_and_password(self):
        admin = User.objects.create_user(
            username='admin',
            password='123456',
            is_staff=True,
        )
        target = User.objects.create_user(
            username='cajero_edit',
            password='123456',
            is_staff=False,
        )
        self.client.force_login(admin)

        response = self.client.post(
            f'/users/editar/{target.id}/',
            {
                'email': 'actualizado@test.com',
                'first_name': 'Nombre',
                'last_name': 'Actualizado',
                'password1': 'ClaveSegura123!',
                'password2': 'ClaveSegura123!',
                'rol': 'administrador',
            },
            follow=True,
        )

        self.assertContains(response, 'actualizado exitosamente')
        target.refresh_from_db()
        self.assertEqual(target.email, 'actualizado@test.com')
        self.assertTrue(target.is_staff)
        self.assertTrue(target.check_password('ClaveSegura123!'))

    def test_admin_can_delete_user_but_not_own_account(self):
        admin = User.objects.create_user(
            username='admin',
            password='123456',
            is_staff=True,
        )
        target = User.objects.create_user(
            username='cajero_delete',
            password='123456',
            is_staff=False,
        )
        self.client.force_login(admin)

        response = self.client.post(f'/users/eliminar/{target.id}/', follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(pk=target.id).exists())

        response_own = self.client.post(f'/users/eliminar/{admin.id}/', follow=True)

        self.assertContains(response_own, 'No se puede eliminar el usuario administrador que se encuentra en uso')

    def test_logout_invalidates_the_current_session(self):
        user = User.objects.create_user(
            username='cajero',
            password='123456',
            is_staff=False,
        )
        self.client.force_login(user)

        response = self.client.post('/accounts/logout/')

        self.assertRedirects(response, '/accounts/login/')
        self.assertNotIn('_auth_user_id', self.client.session)
