import os
import secrets
from django.conf import settings
from django.contrib.auth import authenticate
from django.db.models import Q
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from apps.progression.engine import get_or_create_profile
from .models import Department, Organization, User
from .serializers import LoginSerializer, RegisterSerializer, build_org_analytics, serialize_full_user


def _issue_tokens_for_user(user: User) -> dict:
    refresh = RefreshToken.for_user(user)
    return {
        "access": str(refresh.access_token),
        "refresh": str(refresh),
    }


class GuestLoginView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        lang = request.data.get("language", "uz")
        if lang not in ("uz", "ru", "en"):
            lang = "uz"
        num_suffix = secrets.randbelow(900) + 100
        username = f"oquvchi_{num_suffix}"
        while User.objects.filter(username=username).exists():
            num_suffix = secrets.randbelow(9000) + 1000
            username = f"oquvchi_{num_suffix}"

        org = Organization.objects.first()
        dept = Department.objects.filter(organization=org).first() if org else None

        guest_titles = {"uz": "O'quvchi", "ru": "Ученик", "en": "Learner"}
        user = User(
            username=username,
            display_name=f"{guest_titles.get(lang, 'O\'quvchi')} #{num_suffix}",
            email=None,
            language=lang,
            is_guest=True,
            organization=org,
            department=dept,
            avatar_seed=f"cactus-{secrets.randbelow(8) + 1:02d}",
        )
        user.set_password(secrets.token_urlsafe(16))
        user.save()
        get_or_create_profile(user)
        tokens = _issue_tokens_for_user(user)
        return Response(
            {
                "tokens": tokens,
                "user": serialize_full_user(user, lang_override=lang),
            },
            status=status.HTTP_201_CREATED,
        )


class RegisterView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        ser = RegisterSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data

        if User.objects.filter(email__iexact=d["email"]).exists():
            return Response(
                {"detail": "Bu email manzili allaqachon ro'yxatdan o'tgan."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        org = None
        dept = None
        if d.get("invite_code"):
            org = Organization.objects.filter(invite_code__iexact=d["invite_code"].strip()).first()
            if org and d.get("department_name"):
                dept, _ = Department.objects.get_or_create(
                    organization=org, name=d["department_name"].strip()
                )
        if not org:
            org = Organization.objects.first()
            dept = Department.objects.filter(organization=org).first() if org else None

        # Seamless Guest -> Registered upgrade if authenticated as guest!
        if request.user and request.user.is_authenticated and getattr(request.user, "is_guest", False):
            user: User = request.user
            if (
                user.username.lower() != d["username"].lower()
                and User.objects.filter(username__iexact=d["username"]).exists()
            ):
                return Response(
                    {"detail": "Bu foydalanuvchi nomi band."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            user.username = d["username"]
            user.display_name = d["username"]
            user.email = d["email"].lower()
            user.set_password(d["password"])
            user.language = d["language"]
            user.is_guest = False
            if org:
                user.organization = org
            if dept:
                user.department = dept
            user.save()
        else:
            if User.objects.filter(username__iexact=d["username"]).exists():
                return Response(
                    {"detail": "Bu foydalanuvchi nomi band."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            user = User.objects.create_user(
                username=d["username"],
                display_name=d["username"],
                email=d["email"].lower(),
                password=d["password"],
                language=d["language"],
                is_guest=False,
                organization=org,
                department=dept,
            )
            get_or_create_profile(user)

        tokens = _issue_tokens_for_user(user)
        return Response(
            {"tokens": tokens, "user": serialize_full_user(user)},
            status=status.HTTP_201_CREATED,
        )


class LoginView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        ser = LoginSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        ident = ser.validated_data["identifier"].strip()
        pwd = ser.validated_data["password"]

        candidate = User.objects.filter(Q(email__iexact=ident) | Q(username__iexact=ident)).first()
        if not candidate:
            return Response(
                {"detail": "Login yoki parol noto'g'ri."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        user = authenticate(request, username=candidate.username, password=pwd)
        if not user:
            return Response(
                {"detail": "Login yoki parol noto'g'ri."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        tokens = _issue_tokens_for_user(user)
        return Response({"tokens": tokens, "user": serialize_full_user(user)})


class MeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        lang = request.query_params.get("lang")
        return Response({"user": serialize_full_user(request.user, lang_override=lang)})

    def patch(self, request):
        user: User = request.user
        if "display_name" in request.data:
            name = str(request.data["display_name"]).strip()[:64]
            if len(name) >= 2:
                user.display_name = name
        if "language" in request.data and request.data["language"] in ("uz", "ru", "en"):
            user.language = request.data["language"]
        if "theme_preference" in request.data and request.data["theme_preference"] in ("dark", "light"):
            user.theme_preference = request.data["theme_preference"]
        if "is_private_profile" in request.data:
            user.is_private_profile = bool(request.data["is_private_profile"])
        if "invite_code" in request.data:
            code = str(request.data["invite_code"]).strip()
            org = Organization.objects.filter(invite_code__iexact=code).first()
            if org:
                user.organization = org
                user.department = Department.objects.filter(organization=org).first()
        user.save()
        return Response({"user": serialize_full_user(user)})

    def delete(self, request):
        """Permanently deletes the account and all its game data (Google Play account-deletion
        requirement). Registered accounts must confirm with their password."""
        user: User = request.user
        if user.is_staff or user.is_superuser:
            return Response(
                {"detail": "Staff accounts cannot be deleted from the app."},
                status=status.HTTP_403_FORBIDDEN,
            )
        if not user.is_guest:
            password = str(request.data.get("password", ""))
            if not password or not user.check_password(password):
                return Response(
                    {"detail": "Parol noto'g'ri."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        user.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class TeamAnalyticsView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        org = request.user.organization or Organization.objects.first()
        if not org:
            return Response({"organization": None, "departments": []})
        return Response(build_org_analytics(org))


class AIConfigView(APIView):
    """Read-only AI status for staff. Keys are configured via environment variables only."""

    permission_classes = [permissions.IsAdminUser]

    def get(self, _request):
        key = (os.getenv("GEMINI_API_KEY") or getattr(settings, "GEMINI_API_KEY", "")).strip()
        active = bool(key and not key.startswith("demo_"))
        return Response(
            {
                "gemini_configured": active,
                "chat_model": "gemini-2.5-flash" if active else "cactus-neural-stage-engine",
                "tts_engine": "edge-neural-mp3",
            }
        )
