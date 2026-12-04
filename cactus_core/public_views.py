"""Public web pages required by Google Play: privacy policy and account deletion."""
from django.conf import settings
from django.contrib.auth import authenticate
from django.core.cache import cache
from django.db.models import Q
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from apps.accounts.models import User

LANGS = ("uz", "ru", "en")
DELETE_ATTEMPTS_PER_10_MIN = 5


def _lang(request) -> str:
    lang = request.GET.get("lang") or request.POST.get("lang") or "uz"
    return lang if lang in LANGS else "uz"


def privacy_policy(request):
    return render(
        request,
        "public/privacy.html",
        {"lang": _lang(request), "support_email": settings.SUPPORT_EMAIL, "app_name": "Cactus"},
    )


def _client_ip(request) -> str:
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return forwarded.split(",")[0].strip() if forwarded else request.META.get("REMOTE_ADDR", "")


@require_http_methods(["GET", "POST"])
def delete_account(request):
    lang = _lang(request)
    ctx = {"lang": lang, "support_email": settings.SUPPORT_EMAIL, "state": "form"}
    if request.method == "POST":
        key = f"public-delete-attempts:{_client_ip(request)}"
        attempts = cache.get(key, 0)
        if attempts >= DELETE_ATTEMPTS_PER_10_MIN:
            ctx["state"] = "throttled"
            return render(request, "public/delete_account.html", ctx, status=429)
        cache.set(key, attempts + 1, timeout=600)

        identifier = request.POST.get("identifier", "").strip()
        password = request.POST.get("password", "")
        candidate = User.objects.filter(Q(email__iexact=identifier) | Q(username__iexact=identifier)).first()
        user = authenticate(request, username=candidate.username, password=password) if candidate else None
        if not user or user.is_staff or user.is_superuser:
            ctx["state"] = "invalid"
            return render(request, "public/delete_account.html", ctx, status=400)
        user.delete()
        ctx["state"] = "deleted"
    return render(request, "public/delete_account.html", ctx)
