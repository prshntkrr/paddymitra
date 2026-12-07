"""Create (or repair) the default Administrator account.

Idempotent and safe to run on every deploy: an existing account keeps its
password unless --reset-password is passed, so a re-run cannot silently
revert a password an administrator has already changed.

    DEFAULT_ADMIN_PASSWORD='...' python manage.py create_default_admin
    python manage.py create_default_admin --password='...'
    python manage.py create_default_admin --reset-password --password='...'

THERE IS NO DEFAULT PASSWORD IN THIS FILE, DELIBERATELY.

A password written here would be in the repository's history permanently, and
public to everyone who can read it — now and after anyone leaves. Supplying it
is the operator's job, so the command refuses to invent one and fails with a
clear message instead. Put it in the server's .env as DEFAULT_ADMIN_PASSWORD,
or pass --password for a one-off run.

Creating the account is still only a bootstrap: the password reaches the shell
history of whoever runs it, so change it from the Users screen once you are
signed in.
"""
import os

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import Role, User

DEFAULT_EMAIL = "admin@irri.co"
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
            default=os.environ.get("DEFAULT_ADMIN_PASSWORD", ""),
            help="Required when creating the account or resetting its password.",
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

        # Decide whether a password is needed BEFORE writing anything, so a
        # missing one fails with an explanation instead of leaving a new
        # account that nobody can sign in to.
        existing = User.objects.filter(email=email).first()
        needs_password = (
            existing is None
            or options["reset_password"]
            or not existing.has_usable_password()
        )
        if needs_password and not password:
            raise CommandError(
                "No password supplied. Set DEFAULT_ADMIN_PASSWORD in the "
                "environment or pass --password='...'. There is no default in "
                "the source, so that a credential never enters git history."
            )

        role, _ = Role.objects.get_or_create(
            name=Role.ADMINISTRATOR,
            defaults={"description": "Full system access"},
        )

        user, created = User.objects.get_or_create(
            email=email,
            defaults={
                # `username` is derived in User.save(); setting it from the
                # email's local part collided with an existing "admin".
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

        if needs_password:
            user.set_password(password)

        user.save()      # derives is_active from status

        verb = "Created" if created else "Repaired"
        self.stdout.write(self.style.SUCCESS(f"{verb} administrator: {email}"))

        if needs_password:
            self.stdout.write(
                "  Password set from the supplied value. Change it from the "
                "Users screen once you are signed in — it is in the shell "
                "history of whoever ran this."
            )
        else:
            self.stdout.write(
                "  Existing password left untouched "
                "(pass --reset-password to change it)."
            )
