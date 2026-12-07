from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from core.mixins import RoleRequiredMixin

from .forms import EmailAuthenticationForm, UserCreateForm, UserUpdateForm
from .models import User


class LoginView(auth_views.LoginView):
    template_name = "registration/login.html"
    authentication_form = EmailAuthenticationForm
    redirect_authenticated_user = True


class LogoutView(auth_views.LogoutView):
    next_page = "accounts:login"


class AdminOnlyMixin(RoleRequiredMixin):
    required_roles = ("Administrator",)


class UserListView(AdminOnlyMixin, ListView):
    model = User
    template_name = "accounts/users_list.html"
    context_object_name = "users"
    paginate_by = 50

    def get_queryset(self):
        # The previous .exclude(is_superuser=False, role__isnull=True, email="")
        # was a no-op: exclude() with three kwargs drops only the rows matching
        # all three at once, and `email` is unique and never blank, so the
        # condition could not be true. It read like a filter while filtering
        # nothing. Every user belongs on this screen, so it is simply gone.
        return User.objects.select_related("role").order_by("status", "email")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        qs = User.objects.all()
        ctx["total_users"] = qs.count()
        # Counted on `status` alone now. is_active is derived from it in
        # User.save(), so filtering on both could only ever disagree.
        ctx["active_users"] = qs.filter(status=User.STATUS_ACTIVE).count()
        ctx["inactive_users"] = qs.filter(status=User.STATUS_INACTIVE).count()
        from .models import Role
        ctx["roles_defined"] = Role.objects.count()
        ctx["all_roles"] = Role.objects.all()
        return ctx


class UserCreateView(AdminOnlyMixin, CreateView):
    model = User
    form_class = UserCreateForm
    template_name = "accounts/user_form.html"
    success_url = reverse_lazy("accounts:users_list")

    def form_valid(self, form):
        messages.success(self.request, "User created.")
        return super().form_valid(form)


class UserUpdateView(AdminOnlyMixin, UpdateView):
    model = User
    form_class = UserUpdateForm
    template_name = "accounts/user_form.html"
    success_url = reverse_lazy("accounts:users_list")

    def get_form_kwargs(self):
        # The form needs to know WHO is editing, not only who is edited, so it
        # can refuse an administrator removing their own access.
        kwargs = super().get_form_kwargs()
        kwargs["acting_user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        messages.success(self.request, "User updated.")
        return super().form_valid(form)


class UserDeleteView(AdminOnlyMixin, DeleteView):
    model = User
    template_name = "accounts/user_confirm_delete.html"
    success_url = reverse_lazy("accounts:users_list")

    def post(self, request, *args, **kwargs):
        """Block the two deletions that lock people out.

        The list template already hides the Delete button for the acting
        user's own row, but a hidden button is not a control — the URL is
        guessable and the confirm page is reachable directly. The rule has to
        live on the request that actually deletes.
        """
        user = self.get_object()
        if user.pk == request.user.pk:
            messages.error(
                request,
                "You cannot delete your own account. Ask another "
                "administrator to do it.",
            )
            return redirect(self.success_url)
        if user.is_last_administrator:
            messages.error(
                request,
                "This is the last active administrator and cannot be deleted. "
                "Promote another user to Administrator first.",
            )
            return redirect(self.success_url)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        messages.success(self.request, "User deleted.")
        return super().form_valid(form)


class UserToggleStatusView(AdminOnlyMixin, View):
    """Flip a user between Active and Inactive from the list screen.

    POST only: this changes state, so it must not be reachable by a link
    somebody can be tricked into loading, and CSRF protection applies.
    """

    def post(self, request, pk):
        user = get_object_or_404(User, pk=pk)
        deactivating = user.status == User.STATUS_ACTIVE

        if deactivating and user.pk == request.user.pk:
            messages.error(request, "You cannot deactivate your own account.")
        elif deactivating and user.is_last_administrator:
            messages.error(
                request,
                "This is the last active administrator and cannot be "
                "deactivated. Promote another user to Administrator first.",
            )
        else:
            user.status = (
                User.STATUS_INACTIVE if deactivating else User.STATUS_ACTIVE
            )
            user.save()          # derives is_active, so the block is real
            messages.success(
                request,
                f"{user.display_name} is now {user.status.lower()}.",
            )
        return redirect("accounts:users_list")
