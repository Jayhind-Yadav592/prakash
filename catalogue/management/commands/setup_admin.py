import getpass
import os
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from catalogue.models import UserSecurityProfile


class Command(BaseCommand):
    help = "Creates or updates a staff/administrator account securely (no default password or plaintext output)."

    def add_arguments(self, parser):
        parser.add_argument('--username', default='admin', help='Username for the admin account')
        parser.add_argument('--password', default=None, help='Strong password (or set DJANGO_ADMIN_PASSWORD env var)')
        parser.add_argument('--email', default='', help='Email address for the account')
        parser.add_argument('--role', default='superadmin', choices=['viewer', 'catalog_editor', 'superadmin'])

    def handle(self, *args, **options):
        username = options['username'].strip()
        role = options['role']
        email = options['email'].strip()
        password = options['password'] or os.environ.get('DJANGO_ADMIN_PASSWORD', '')

        if not password:
            password = getpass.getpass('Enter strong admin password (min 12 chars): ')
            confirm = getpass.getpass('Confirm admin password: ')
            if password != confirm:
                raise CommandError('Passwords do not match.')

        is_super = (role == 'superadmin')
        user, created = User.objects.get_or_create(
            username=username,
            defaults={'email': email, 'is_staff': True, 'is_superuser': is_super, 'is_active': True}
        )

        try:
            validate_password(password, user=user)
        except ValidationError as exc:
            raise CommandError('Password rejected by policy: ' + ' '.join(exc.messages))

        user.set_password(password)
        if email:
            user.email = email
        user.is_staff = True
        user.is_superuser = is_super
        user.is_active = True
        user.save()

        UserSecurityProfile.objects.update_or_create(
            user=user,
            defaults={'role': role, 'failed_login_count': 0, 'locked_until': None},
        )

        action = "Created" if created else "Updated"
        self.stdout.write(self.style.SUCCESS(f"[OK] {action} staff user '{username}' (role={role}). Password is never printed."))
        self.stdout.write("     Dashboard Login: /dashboard/login/ (enable 2FA in Security & 2FA tab)")
