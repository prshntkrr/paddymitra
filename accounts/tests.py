"""User and role management: the lockout and access rules.

These exist because the holes they cover were all silent. Nothing crashed,
nothing logged, and the screens showed exactly what an administrator expected
to see — a deactivated user who was still signing in, and a Delete button that
the template hid but the URL did not.

Grouped by what goes wrong if the rule is lost:

  StatusTests            a deactivated account that can still sign in
  LockoutGuardTests      an administrator who removes their own access, or
                         the organisation's last one
  AccessTests            a non-administrator reaching the user screens
  DefaultAdminTests      the bootstrap command running twice
"""
import os
from io import StringIO
from unittest import mock

from django.contrib.auth import authenticate
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.urls import reverse

from accounts.forms import EmailAuthenticationForm, UserUpdateForm
from accounts.models import Role, User

PASSWORD = "T3st-passphrase!2027"


def make_user(email, role_name=None, **extra):
    # No `username`: User.save() derives it. Passing one here would hide the
    # very collision these tests exist to prevent.
    role = Role.objects.get(name=role_name) if role_name else None
    return User.objects.create_user(
        email=email, password=PASSWORD, role=role, **extra,
    )


class RolesFixture(TestCase):
    """The four canonical roles, as the seed command creates them."""

    @classmethod
    def setUpTestData(cls):
        for name in (Role.ADMINISTRATOR, Role.EDITOR,
                     Role.KNOWLEDGE_WORKER, Role.REVIEWER):
            Role.objects.get_or_create(name=name)


class UsernameTests(RolesFixture):
    """`username` is unused for login but unique in the schema.

    Every caller used to derive it from the email's local part, which is not
    unique. create_default_admin died on
    "Duplicate entry 'admin' for key 'accounts_user.username'" because
    admin@irri.local already held "admin", and the Add User screen would have
    returned a 500 on the same input.
    """

    def test_two_addresses_sharing_a_local_part_can_both_exist(self):
        make_user("admin@irri.local", Role.ADMINISTRATOR)
        make_user("admin@irri.co", Role.ADMINISTRATOR)      # must not raise
        self.assertEqual(2, User.objects.filter(email__startswith="admin@").count())
        self.assertEqual(
            2, User.objects.filter(email__startswith="admin@")
            .values("username").distinct().count())

    def test_a_username_given_explicitly_is_respected(self):
        user = User.objects.create_user(
            email="explicit@irri.co", password=PASSWORD, username="chosen")
        self.assertEqual("chosen", user.username)

    def test_the_derived_username_fits_the_column(self):
        long_email = ("x" * 200) + "@irri.co"
        user = User.objects.create_user(email=long_email, password=PASSWORD)
        self.assertLessEqual(len(user.username), 150)

    def test_a_truncation_collision_still_resolves(self):
        first = ("y" * 200) + "@irri.co"
        second = ("y" * 200) + "@irri.org"     # identical for 150 characters
        a = User.objects.create_user(email=first, password=PASSWORD)
        b = User.objects.create_user(email=second, password=PASSWORD)
        self.assertNotEqual(a.username, b.username)
        self.assertLessEqual(len(b.username), 150)

    def test_resaving_a_user_keeps_their_username(self):
        user = make_user("stable@irri.co", Role.EDITOR)
        original = user.username
        user.full_name = "Renamed"
        user.save()
        user.refresh_from_db()
        self.assertEqual(original, user.username)


class StatusTests(RolesFixture):
    def test_an_inactive_user_cannot_authenticate(self):
        # THE ORIGINAL BUG. `status` was a second switch beside is_active, and
        # only is_active was consulted at login — so Inactive showed in the
        # list, counted on the dashboard, and let the user straight in.
        user = make_user("inactive@irri.co", Role.EDITOR)
        user.status = User.STATUS_INACTIVE
        user.save()
        self.assertIsNone(
            authenticate(email="inactive@irri.co", password=PASSWORD))

    def test_saving_derives_is_active_from_status(self):
        user = make_user("derived@irri.co", Role.EDITOR)
        self.assertTrue(user.is_active)
        user.status = User.STATUS_INACTIVE
        user.save()
        self.assertFalse(user.is_active)
        user.status = User.STATUS_ACTIVE
        user.save()
        self.assertTrue(user.is_active)

    def test_the_login_form_refuses_a_status_set_behind_saves_back(self):
        # queryset.update() bypasses save(), so is_active stays stale. The
        # form check is the layer that still catches it.
        user = make_user("bulk@irri.co", Role.EDITOR)
        User.objects.filter(pk=user.pk).update(status=User.STATUS_INACTIVE)
        user.refresh_from_db()
        self.assertTrue(user.is_active)        # stale, as expected

        form = EmailAuthenticationForm(
            data={"username": "bulk@irri.co", "password": PASSWORD})
        self.assertFalse(form.is_valid())
        self.assertIn("inactive", str(form.errors).lower())

    def test_an_active_user_still_authenticates(self):
        make_user("active@irri.co", Role.EDITOR)
        self.assertIsNotNone(
            authenticate(email="active@irri.co", password=PASSWORD))


class LockoutGuardTests(RolesFixture):
    def setUp(self):
        self.admin = make_user("admin1@irri.co", Role.ADMINISTRATOR)
        self.other_admin = make_user("admin2@irri.co", Role.ADMINISTRATOR)
        self.editor = make_user("editor@irri.co", Role.EDITOR)
        self.client.force_login(self.admin)

    def _update_payload(self, user, **overrides):
        payload = {
            "email": user.email,
            "full_name": user.full_name,
            "phone": user.phone,
            "role": user.role_id,
            "organization_type": user.organization_type,
            "status": user.status,
        }
        payload.update(overrides)
        return payload

    # -- self-demotion ----------------------------------------------------

    def test_an_admin_cannot_demote_themselves(self):
        form = UserUpdateForm(
            data=self._update_payload(
                self.admin, role=Role.objects.get(name=Role.EDITOR).pk),
            instance=self.admin,
            acting_user=self.admin,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("your own administrator access", str(form.errors))

    def test_an_admin_cannot_deactivate_themselves(self):
        form = UserUpdateForm(
            data=self._update_payload(
                self.admin, status=User.STATUS_INACTIVE),
            instance=self.admin,
            acting_user=self.admin,
        )
        self.assertFalse(form.is_valid())

    def test_an_admin_can_demote_a_different_admin(self):
        # The guard must not seize up: with two admins this is legitimate.
        form = UserUpdateForm(
            data=self._update_payload(
                self.other_admin, role=Role.objects.get(name=Role.EDITOR).pk),
            instance=self.other_admin,
            acting_user=self.admin,
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_an_ordinary_edit_to_ones_own_account_is_allowed(self):
        # Only losing admin access is blocked, not editing yourself at all.
        form = UserUpdateForm(
            data=self._update_payload(self.admin, full_name="Renamed"),
            instance=self.admin,
            acting_user=self.admin,
        )
        self.assertTrue(form.is_valid(), form.errors)

    # -- last administrator ------------------------------------------------

    def test_the_last_admin_cannot_be_demoted(self):
        self.other_admin.delete()
        form = UserUpdateForm(
            data=self._update_payload(
                self.admin, role=Role.objects.get(name=Role.EDITOR).pk),
            instance=self.admin,
            acting_user=self.editor,            # someone else entirely
        )
        self.assertFalse(form.is_valid())
        self.assertIn("last active administrator", str(form.errors))

    def test_is_last_administrator_counts_only_active_admins(self):
        self.other_admin.status = User.STATUS_INACTIVE
        self.other_admin.save()
        # An inactive admin cannot sign in, so it does not count as cover.
        self.assertTrue(self.admin.is_last_administrator)

    def test_is_last_administrator_is_false_for_a_non_admin(self):
        self.assertFalse(self.editor.is_last_administrator)

    # -- deletion ----------------------------------------------------------

    def test_an_admin_cannot_delete_their_own_account(self):
        # The list template hides this button, but a hidden button is not a
        # control — the URL is guessable.
        resp = self.client.post(
            reverse("accounts:user_delete", args=[self.admin.pk]))
        self.assertEqual(302, resp.status_code)
        self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())

    def test_the_last_admin_cannot_be_deleted(self):
        self.client.force_login(self.other_admin)
        self.admin.delete()
        resp = self.client.post(
            reverse("accounts:user_delete", args=[self.other_admin.pk]))
        self.assertEqual(302, resp.status_code)
        self.assertTrue(User.objects.filter(pk=self.other_admin.pk).exists())

    def test_an_ordinary_user_can_still_be_deleted(self):
        self.client.post(
            reverse("accounts:user_delete", args=[self.editor.pk]))
        self.assertFalse(User.objects.filter(pk=self.editor.pk).exists())

    # -- status toggle -----------------------------------------------------

    def test_the_toggle_deactivates_and_reactivates(self):
        url = reverse("accounts:user_toggle_status", args=[self.editor.pk])
        self.client.post(url)
        self.editor.refresh_from_db()
        self.assertEqual(User.STATUS_INACTIVE, self.editor.status)
        self.assertFalse(self.editor.is_active)

        self.client.post(url)
        self.editor.refresh_from_db()
        self.assertEqual(User.STATUS_ACTIVE, self.editor.status)
        self.assertTrue(self.editor.is_active)

    def test_the_toggle_refuses_the_last_admin(self):
        self.other_admin.delete()
        self.client.post(
            reverse("accounts:user_toggle_status", args=[self.admin.pk]))
        self.admin.refresh_from_db()
        self.assertEqual(User.STATUS_ACTIVE, self.admin.status)

    def test_the_toggle_rejects_GET(self):
        # State changes must not ride on a link somebody can be made to load.
        resp = self.client.get(
            reverse("accounts:user_toggle_status", args=[self.editor.pk]))
        self.assertEqual(405, resp.status_code)


class AccessTests(RolesFixture):
    def test_an_editor_cannot_reach_the_user_list(self):
        self.client.force_login(make_user("ed@irri.co", Role.EDITOR))
        self.assertEqual(
            403, self.client.get(reverse("accounts:users_list")).status_code)

    def test_a_user_with_no_role_cannot_reach_the_user_list(self):
        self.client.force_login(make_user("norole@irri.co"))
        self.assertEqual(
            403, self.client.get(reverse("accounts:users_list")).status_code)

    def test_an_anonymous_visitor_is_sent_to_login(self):
        resp = self.client.get(reverse("accounts:users_list"))
        self.assertEqual(302, resp.status_code)
        self.assertIn("login", resp["Location"])

    def test_an_administrator_gets_in(self):
        self.client.force_login(make_user("boss@irri.co", Role.ADMINISTRATOR))
        self.assertEqual(
            200, self.client.get(reverse("accounts:users_list")).status_code)

    def test_every_user_appears_on_the_list(self):
        # The old queryset carried a no-op exclude() that read like a filter.
        admin = make_user("boss2@irri.co", Role.ADMINISTRATOR)
        make_user("plain@irri.co")
        self.client.force_login(admin)
        resp = self.client.get(reverse("accounts:users_list"))
        self.assertContains(resp, "plain@irri.co")


class DefaultAdminTests(TestCase):
    """The bootstrap command. It runs on deploys, so re-running must be safe."""

    BOOTSTRAP = "Bootstrap#Pass2027"

    def create(self, *args, password=None, **kwargs):
        # stdout is swallowed, not just quieted: the command reports through
        # self.stdout.write, which verbosity=0 does not suppress, so a run
        # otherwise prints six lines per test and buries a real failure.
        return call_command(
            "create_default_admin",
            f"--password={password or self.BOOTSTRAP}",
            *args, verbosity=0, stdout=StringIO(), **kwargs,
        )

    def test_it_creates_a_usable_administrator(self):
        self.create()
        user = User.objects.get(email="admin@irri.co")
        self.assertEqual(Role.ADMINISTRATOR, user.role.name)
        self.assertTrue(user.is_active)
        self.assertTrue(user.is_staff)
        self.assertIsNotNone(
            authenticate(email="admin@irri.co", password=self.BOOTSTRAP))

    def test_it_refuses_to_invent_a_password(self):
        # The point of having no default in the source: the command must fail
        # loudly rather than create an account with a guessable credential.
        with self.assertRaises(CommandError):
            call_command("create_default_admin", verbosity=0, stdout=StringIO())
        self.assertFalse(User.objects.filter(email="admin@irri.co").exists())

    def test_running_it_twice_does_not_reset_a_changed_password(self):
        # Safe on every deploy means it must not undo a password an
        # administrator has since changed.
        self.create()
        user = User.objects.get(email="admin@irri.co")
        user.set_password("something-else-entirely")
        user.save()

        self.create()
        self.assertIsNotNone(
            authenticate(email="admin@irri.co",
                         password="something-else-entirely"))
        self.assertEqual(1, User.objects.filter(email="admin@irri.co").count())

    def test_a_repeat_run_needs_no_password_at_all(self):
        # Follows from the above: with the account already usable, a deploy
        # script can call this without the credential in its environment.
        self.create()
        call_command("create_default_admin", verbosity=0, stdout=StringIO())   # must not raise
        self.assertIsNotNone(
            authenticate(email="admin@irri.co", password=self.BOOTSTRAP))

    def test_reset_password_replaces_it(self):
        self.create()
        self.create("--reset-password", password="Rotated#Pass2027")
        self.assertIsNotNone(
            authenticate(email="admin@irri.co", password="Rotated#Pass2027"))

    def test_it_repairs_an_admin_that_lost_its_role(self):
        self.create()
        User.objects.filter(email="admin@irri.co").update(
            role=None, status=User.STATUS_INACTIVE)

        self.create()
        user = User.objects.get(email="admin@irri.co")
        self.assertEqual(Role.ADMINISTRATOR, user.role.name)
        self.assertEqual(User.STATUS_ACTIVE, user.status)
        self.assertTrue(user.is_active)

    def test_a_supplied_email_is_used(self):
        self.create("--email=boss@example.org", password="Another#Pass2027")
        self.assertIsNotNone(
            authenticate(email="boss@example.org", password="Another#Pass2027"))

    def test_the_password_can_come_from_the_environment(self):
        with mock.patch.dict(
            os.environ, {"DEFAULT_ADMIN_PASSWORD": "FromEnv#Pass2027"}
        ):
            call_command("create_default_admin", verbosity=0, stdout=StringIO())
        self.assertIsNotNone(
            authenticate(email="admin@irri.co", password="FromEnv#Pass2027"))
