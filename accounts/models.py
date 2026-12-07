from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models


class Role(models.Model):
    ADMINISTRATOR = "Administrator"
    EDITOR = "Editor"
    KNOWLEDGE_WORKER = "Knowledge Worker"
    REVIEWER = "Reviewer"
    ROLE_CHOICES = [
        (ADMINISTRATOR, "Administrator"),
        (EDITOR, "Editor"),
        (KNOWLEDGE_WORKER, "Knowledge Worker"),
        (REVIEWER, "Reviewer"),
    ]

    name = models.CharField(max_length=64, unique=True, choices=ROLE_CHOICES)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class UserManager(BaseUserManager):
    """Email-based user manager."""

    use_in_migrations = True

    def _create_user(self, email, password, **extra):
        if not email:
            raise ValueError("Email is required")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        if extra.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self._create_user(email, password, **extra)


class User(AbstractUser):
    """
    Custom user: email is the login field.
    `username` is still present (required by AbstractUser) but not used for login.
    """

    ORG_IRRI = "IRRI"
    ORG_PRIVATE = "Private Company"
    ORG_NGO = "NGO"
    ORG_KVK = "KVK"
    ORG_UNIVERSITY = "University"
    ORG_GOVT = "Government"
    ORG_OTHER = "Other"
    ORG_CHOICES = [
        (ORG_IRRI, "IRRI"),
        (ORG_PRIVATE, "Private Company"),
        (ORG_NGO, "NGO"),
        (ORG_KVK, "KVK"),
        (ORG_UNIVERSITY, "University"),
        (ORG_GOVT, "Government"),
        (ORG_OTHER, "Other"),
    ]

    STATUS_ACTIVE = "Active"
    STATUS_INACTIVE = "Inactive"
    STATUS_CHOICES = [(STATUS_ACTIVE, "Active"), (STATUS_INACTIVE, "Inactive")]

    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    role = models.ForeignKey(
        Role, on_delete=models.PROTECT, related_name="users", null=True, blank=True
    )
    organization_type = models.CharField(
        max_length=40, choices=ORG_CHOICES, default=ORG_IRRI
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_ACTIVE)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["username"]

    objects = UserManager()

    class Meta:
        ordering = ["email"]

    def __str__(self) -> str:
        return self.full_name or self.email

    def save(self, *args, **kwargs):
        """Keep `is_active` in step with `status`.

        STATUS IS THE SINGLE SOURCE OF TRUTH, AND IT HAS TO BE.

        `status` was added alongside Django's own `is_active`, which gave the
        same concept two switches. Nothing joined them, and only `is_active` is
        consulted when somebody logs in — so an administrator could set a user
        to Inactive, see "Inactive" in the list and in the dashboard count, and
        that user would keep signing in. A deactivation control that does not
        deactivate anybody is worse than no control at all.

        Syncing here rather than in the form covers every writer: the admin
        screens, the Django admin, the seed command and the shell. The one path
        it cannot cover is `queryset.update()`, which bypasses save() by
        design — hence the check in EmailAuthenticationForm as well.

        It also fills `username` when nothing set it — see _derive_username.
        """
        self.is_active = self.status == self.STATUS_ACTIVE
        if not self.username:
            self.username = self._derive_username()
        super().save(*args, **kwargs)

    def _derive_username(self) -> str:
        """A unique `username`, which login ignores but the schema requires.

        AbstractUser keeps `username` unique, and this project logs in by
        email, so the field is dead weight that still has to hold a distinct
        value. Every caller was deriving it the same wrong way — from the
        email's local part, `email.split("@")[0]` — which is not unique:
        admin@irri.local and admin@irri.co both want "admin", and the second
        insert dies on a duplicate-key error a long way from the code that
        caused it. That was a real failure, from create_default_admin, and the
        Add User screen would have produced a 500 the same way.

        The whole email is unique by constraint, so it is the obvious source.
        The suffix loop only covers addresses that differ beyond the
        150-character cut: unlikely, but a wrong guess here is a 500.
        """
        base = (self.email or "").strip().lower()[:150]
        candidate = base
        others = type(self)._default_manager.exclude(pk=self.pk)
        suffix = 1
        while others.filter(username=candidate).exists():
            suffix += 1
            tail = f"-{suffix}"
            candidate = f"{base[:150 - len(tail)]}{tail}"
        return candidate

    @property
    def is_administrator(self) -> bool:
        return bool(self.role and self.role.name == Role.ADMINISTRATOR)

    @property
    def is_last_administrator(self) -> bool:
        """True when demoting or deleting this user would lock everyone out.

        An Administrator is the only role that can reach the user screens, so
        the last one standing cannot be removed, demoted or deactivated. The
        recovery path otherwise is shell access on the server.
        """
        if not self.is_administrator:
            return False
        return (
            type(self)
            ._default_manager.filter(
                role__name=Role.ADMINISTRATOR, status=self.STATUS_ACTIVE
            )
            .exclude(pk=self.pk)
            .count()
            == 0
        )

    @property
    def display_name(self) -> str:
        return self.full_name or self.email.split("@")[0]

    @property
    def initials(self) -> str:
        if self.full_name:
            parts = self.full_name.split()
            if len(parts) >= 2:
                return (parts[0][0] + parts[-1][0]).upper()
            return parts[0][:2].upper()
        return self.email[:2].upper()
