from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework_simplejwt.views import TokenObtainPairView
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from .models import User
from .serializers import UserSerializer, RegisterUserSerializer


def _safe_next_url(request):
    """Return a valid same-host destination, ignoring malformed or unsafe next values."""
    allowed_hosts = {request.get_host()}
    for value in (request.POST.get('next'), request.GET.get('next')):
        candidate = (value or '').strip()
        if not candidate:
            continue
        if not url_has_allowed_host_and_scheme(
            candidate,
            allowed_hosts=allowed_hosts,
            require_https=request.is_secure(),
        ):
            continue

        # Redirect paths/URLs directly. Bare names are accepted only if they
        # resolve to a real URL pattern, preventing reverse('None') failures.
        if '/' in candidate:
            return candidate
        try:
            reverse(candidate)
        except NoReverseMatch:
            continue
        return candidate
    return None


@never_cache
@ensure_csrf_cookie
def unified_login(request):
    """Single credential-based sign-in for both students and staff."""
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            next_url = _safe_next_url(request)

            if hasattr(user, 'student_profile'):
                messages.success(request, f"Welcome, {user.get_full_name() or user.username}!")
                return redirect(next_url or 'student_dashboard')

            # Keep system administration distinct from academic approvals. A user
            # who also has a lecturer profile can still open that portal directly.
            if 'ADMIN' in user.role_names and (user.is_staff or user.is_superuser):
                messages.success(request, f"Welcome back, {user.get_full_name() or user.username}!")
                return redirect(next_url or 'demo_control_centre')

            if getattr(user, 'is_exam_officer', False):
                messages.success(request, f"Welcome back, {user.get_full_name() or user.username}!")
                return redirect(next_url or 'officer_dashboard')

            if getattr(user, 'is_cod', False):
                messages.success(request, f"Welcome back, {user.get_full_name() or user.username}!")
                return redirect(next_url or 'cod_results_dashboard')

            if getattr(user, 'is_dean', False):
                messages.success(request, f"Welcome back, {user.get_full_name() or user.username}!")
                return redirect(next_url or 'dean_results_dashboard')

            if hasattr(user, 'lecturer_profile') or user.is_superuser:
                messages.success(request, f"Welcome back, {user.get_full_name() or user.username}!")
                return redirect(next_url or 'invigilator_dashboard')

            messages.error(request, "This account is not linked to an active student, lecturer, or examination officer profile.")
            return redirect('login')

        messages.error(request, "Invalid username or password. Please try again.")

    return render(request, 'login.html', {
        'next': request.GET.get('next') or request.POST.get('next'),
        'tab_session_id': request.META.get('TAB_SESSION_ID', ''),
    })


@require_POST
def unified_logout(request):
    logout(request)
    messages.info(request, "You have been logged out safely.")
    return redirect('login')

class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    def validate(self, attrs):
        data = super().validate(attrs)
        data['user'] = UserSerializer(self.user).data
        return data

class CustomTokenObtainPairView(TokenObtainPairView):
    serializer_class = CustomTokenObtainPairSerializer

class RegisterView(generics.CreateAPIView):
    queryset = User.objects.all()
    serializer_class = RegisterUserSerializer
    permission_classes = [AllowAny]

class UserProfileView(generics.RetrieveAPIView):
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return self.request.user
