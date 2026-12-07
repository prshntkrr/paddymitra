"""Bring existing rows into line with `status`.

User.save() now derives is_active from status, but save() only runs on future
writes. Any user already in the database keeps whatever the two fields
happened to hold — including the case this whole change exists to fix: status
"Inactive" with is_active True, which still signs in.

Forward: status decides. Backward: a no-op, because there is nothing to
restore — the pre-existing values were the inconsistency.
"""
from django.db import migrations


def sync_is_active(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    User.objects.filter(status="Inactive", is_active=True).update(is_active=False)
    User.objects.filter(status="Active", is_active=False).update(is_active=True)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(sync_is_active, migrations.RunPython.noop),
    ]
