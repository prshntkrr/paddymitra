from django import forms
from django.contrib.auth.forms import AuthenticationForm

from .models import Role, User


class EmailAuthenticationForm(AuthenticationForm):
    """AuthenticationForm that labels the field 'Email' and keeps username compatibility."""

    username = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(attrs={
            "class": "form-control",
            "placeholder": "you@example.com",
            "autofocus": True,
        }),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(attrs={
            "class": "form-control",
            "placeholder": "Enter your password",
        }),
    )

    def confirm_login_allowed(self, user):
        """Refuse an Inactive account at the auth boundary itself.

        User.save() already derives is_active from status, which Django's own
        backend then honours. This is the second line, for the paths that skip
        save(): a bulk queryset.update(), a raw SQL fix, a row edited straight
        in the database. Access control is the wrong place to rely on a single
        layer being reached.
        """
        super().confirm_login_allowed(user)
        if getattr(user, "status", User.STATUS_ACTIVE) == User.STATUS_INACTIVE:
            raise forms.ValidationError(
                "This account is inactive. Contact an administrator.",
                code="inactive",
            )


class UserCreateForm(forms.ModelForm):
    password1 = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(attrs={"class": "form-control"}),
    )
    password2 = forms.CharField(
        label="Confirm password",
        widget=forms.PasswordInput(attrs={"class": "form-control"}),
    )

    class Meta:
        model = User
        fields = (
            "email", "full_name", "phone",
            "role", "organization_type", "status",
        )
        widgets = {
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "full_name": forms.TextInput(attrs={"class": "form-control"}),
            "phone": forms.TextInput(attrs={"class": "form-control"}),
            "role": forms.Select(attrs={"class": "form-control"}),
            "organization_type": forms.Select(attrs={"class": "form-control"}),
            "status": forms.Select(attrs={"class": "form-control"}),
        }

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get("password1")
        p2 = cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            raise forms.ValidationError("Passwords do not match.")
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        # `username` is filled by User.save(). Deriving it here from the
        # email's local part is what broke: two addresses sharing a local part
        # collide on a unique column.
        user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
        return user


class UserUpdateForm(forms.ModelForm):
    new_password = forms.CharField(
        required=False,
        label="Reset password (optional)",
        widget=forms.PasswordInput(attrs={
            "class": "form-control", "placeholder": "Leave blank to keep current",
        }),
    )

    class Meta:
        model = User
        # `is_active` is deliberately NOT editable here. It is derived from
        # `status` in User.save(), so exposing both gave an administrator two
        # controls for one decision that could be set to contradict each other.
        fields = (
            "email", "full_name", "phone",
            "role", "organization_type", "status",
        )
        widgets = {
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "full_name": forms.TextInput(attrs={"class": "form-control"}),
            "phone": forms.TextInput(attrs={"class": "form-control"}),
            "role": forms.Select(attrs={"class": "form-control"}),
            "organization_type": forms.Select(attrs={"class": "form-control"}),
            "status": forms.Select(attrs={"class": "form-control"}),
        }

    def __init__(self, *args, acting_user=None, **kwargs):
        """`acting_user` is who is making the change, not who is being edited."""
        self.acting_user = acting_user
        super().__init__(*args, **kwargs)

    def clean(self):
        """Refuse the two edits that cost an administrator their own access.

        Both are one careless dropdown away, and both are only recoverable
        with shell access on the server:

        1. An administrator demoting or deactivating THEMSELVES, which ends
           the session's access to every screen that manages it.
        2. Anyone demoting or deactivating the LAST active administrator,
           which ends it for the whole organisation.

        Checked here rather than in the view so the Django admin and any other
        ModelForm caller inherits it.
        """
        cleaned = super().clean()
        role = cleaned.get("role")
        status = cleaned.get("status")

        losing_admin = not role or role.name != Role.ADMINISTRATOR
        going_inactive = status == User.STATUS_INACTIVE

        if not (losing_admin or going_inactive):
            return cleaned
        if not self.instance.pk or not self.instance.is_administrator:
            return cleaned

        acting_on_self = (
            self.acting_user is not None
            and self.acting_user.pk == self.instance.pk
        )
        if acting_on_self:
            raise forms.ValidationError(
                "You cannot remove your own administrator access. "
                "Ask another administrator to make this change."
            )
        if self.instance.is_last_administrator:
            raise forms.ValidationError(
                "This is the last active administrator. Promote another user "
                "to Administrator before changing this one."
            )
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        pw = self.cleaned_data.get("new_password")
        if pw:
            user.set_password(pw)
        if commit:
            user.save()
        return user
