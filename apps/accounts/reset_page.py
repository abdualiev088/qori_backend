"""GET/POST /reset-password: the web page the reset email links to.

The app can't open reset links itself yet, so the link opens this page in any
browser. It checks the link, takes a new password with the same rules as the
app (8+ characters, at least one number), signs out every device and tells the
user to sign in again in the app. English and Russian side by side.
"""

from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse
from django.template import engines
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from django.views.decorators.http import require_http_methods

from . import serializers
from .models import User

_PAGE = engines["django"].from_string(
    """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Qori · New password</title>
<style>
  body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
         background: #f2f6f4; color: #14241c; }
  main { max-width: 420px; margin: 0 auto; padding: 48px 20px; }
  .card { background: #fff; border-radius: 22px; padding: 28px 24px; box-shadow: 0 6px 24px rgba(20, 60, 40, .08); }
  h1 { font-size: 24px; margin: 0 0 4px; }
  .ru { color: #5b6b63; }
  p { line-height: 1.45; margin: 8px 0; }
  label { display: block; font-weight: 600; margin: 20px 0 8px; }
  input[type=password] { width: 100%; box-sizing: border-box; font-size: 16px; padding: 14px; border-radius: 14px;
                         border: 1px solid #cfdcd5; }
  button { width: 100%; margin-top: 18px; font-size: 16px; font-weight: 600; padding: 15px; border: 0;
           border-radius: 16px; background: #1f9d55; color: #fff; }
  .error { color: #c0392b; margin-top: 10px; }
  .brand { text-align: center; font-weight: 700; color: #1f9d55; margin-bottom: 16px; letter-spacing: .5px; }
</style>
</head>
<body>
<main>
  <div class="brand">QORI</div>
  <div class="card">
  {% if state == "form" %}
    <h1>Choose a new password</h1>
    <p class="ru">Придумайте новый пароль</p>
    <p>For {{ email }}. At least 8 characters and one number.<br>
       <span class="ru">Не короче 8 символов, хотя бы одна цифра.</span></p>
    <form method="post">
      {% csrf_token %}
      <input type="hidden" name="uid" value="{{ uid }}">
      <input type="hidden" name="token" value="{{ token }}">
      <label for="password">New password · Новый пароль</label>
      <input id="password" name="password" type="password" autocomplete="new-password" required minlength="8" autofocus>
      {% for error in errors %}<p class="error">{{ error }}</p>{% endfor %}
      <button type="submit">Save · Сохранить</button>
    </form>
  {% elif state == "done" %}
    <h1>Password changed</h1>
    <p class="ru">Пароль изменён</p>
    <p>Open Qori and sign in with your new password. Other devices were signed out.<br>
       <span class="ru">Откройте Qori и войдите с новым паролем. На других устройствах вы вышли из аккаунта.</span></p>
  {% else %}
    <h1>This link has expired</h1>
    <p class="ru">Ссылка устарела</p>
    <p>Reset links work once and only for a few days. In Qori, tap “Forgot password?” to get a new one.<br>
       <span class="ru">Ссылка действует один раз и несколько дней. В Qori нажмите «Забыли пароль?», чтобы получить новую.</span></p>
  {% endif %}
  </div>
</main>
</body>
</html>"""
)


def _user_for(uid: str, token: str) -> User | None:
    try:
        user = User.objects.get(pk=force_str(urlsafe_base64_decode(uid)), is_active=True)
    except (ValueError, TypeError, OverflowError, DjangoValidationError, User.DoesNotExist):
        return None
    return user if default_token_generator.check_token(user, token) else None


def _render(request, status=200, **context):
    response = HttpResponse(_PAGE.render(context, request), status=status)
    # The link carries a one-time token: keep it out of caches and referrers.
    response["Cache-Control"] = "no-store"
    response["Referrer-Policy"] = "no-referrer"
    return response


@require_http_methods(["GET", "POST"])
def reset_password_page(request):
    from .views import revoke_all_sessions

    source = request.POST if request.method == "POST" else request.GET
    uid, token = source.get("uid", ""), source.get("token", "")
    user = _user_for(uid, token)
    if user is None:
        return _render(request, status=400, state="expired")

    if request.method == "GET":
        return _render(request, state="form", uid=uid, token=token, email=user.email)

    data = serializers.PasswordResetConfirmSerializer(
        data={"uid": uid, "token": token, "password": request.POST.get("password", "")}
    )
    if not data.is_valid():
        errors = [str(e) for e in data.errors.get("password", [])] or ["Please try again."]
        return _render(request, status=400, state="form", uid=uid, token=token, email=user.email, errors=errors)

    user.set_password(data.validated_data["password"])
    user.save(update_fields=["password"])
    revoke_all_sessions(user)
    return _render(request, state="done")
