"""Create (or repair) the default Administrator account.

Idempotent and safe to run on every deploy: an existing account keeps its
password unless --reset-password is passed, so a re-run cannot silently
revert a password an administrator has already changed.

    python manage.py create_default_admin
    python manage.py create_default_admin --reset-password
    DEFAULT_ADMIN_EMAIL=... DEFAULT_ADMIN_PASSWORD=... python manage.py create_default_admin

THE DEFAULT PASSWORD IS A BOOTSTRAP CREDENTIAL, NOT A PRODUCTION ONE. It is
written here in plain text, so treat it as public the moment this repository is
cloned, shared or pushed. Override it with DEFAULT_ADMIN_PASSWORD on any host
that is reachable from outside, or change it from the Users screen straight
after the first sign-in. The command prints a reminder when the baked-in
default is used.
"""
import os

from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.models import Role, User

DEFAULT_EMAIL = "admin@irri.co"
DEFAULT_PASSWORD = "Admin#2027"
DEFAULT_NAME = "System Administrator"


class Command(BaseCommand):
    help = "Create or repair the default Administrator account (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--email",
            default=os.environ.get("DEFAULT_ADMIN_EMAIL", DEFAULT_EMAIL),
        )
        parser.add_argument(
            "--password",
            default=os.environ.get("DEFAULT_ADMIN_PASSWORD", DEFAULT_PASSWORD),
        )
        parser.add_argument(
            "--reset-password",
            action="store_true",
            help="Reset the password even if the account already exists.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        email = options["email"].strip().lower()
        password = options["password"]

        role, _ = Role.objects.get_or_create(
            name=Role.ADMINISTRATOR,
            defaults={"description": "Full system access"},
        )

        user, created = User.objects.get_or_create(
            email=email,
            defaults={
                "username": email.split("@")[0],
                "full_name": DEFAULT_NAME,
                "role": role,
                "organization_type": User.ORG_IRRI,
                "status": User.STATUS_ACTIVE,
                "is_staff": True,
                "is_superuser": True,
            },
        )

        # Repair an existing row rather than leaving it half-configured: an
        # account that exists but has lost its role cannot reach the screens
        # that would restore it.
        if not created:
            user.role = role
            user.status = User.STATUS_ACTIVE
            user.is_staff = True
            user.is_superuser = True

        if created or options["reset_password"] or not user.has_usable_password():
            user.set_password(password)

        user.save()      # derives is_active from status

        verb = "Created" if created else "Repaired"
        self.stdout.write(self.style.SUCCESS(f"{verb} administrator: {email}"))

        if created or options["reset_password"]:
            if password == DEFAULT_PASSWORD:
                self.stdout.write(
                    self.style.WARNING(
                        "  Password is the built-in default, which is public in "
                        "the source. Change it from the Users screen after "
                        "signing in, or set DEFAULT_ADMIN_PASSWORD and re-run "
                        "with --reset-password."
                    )
                )
            else:
                self.stdout.write("  Password set from the supplied value.")
        else:
            self.stdout.write(
                "  Existing password left untouched "
                "(pass --reset-password to change it)."
            )
