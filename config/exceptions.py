"""Every API error has the same shape, so the app can show it next to the right field.

    {"error": {"code": "invalid_credentials", "message": "...", "fields": {"email": ["..."]}}}

`fields` appears only for validation errors.
"""

from rest_framework import exceptions
from rest_framework.views import exception_handler as drf_exception_handler


def exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    if response is None:
        return None

    if isinstance(exc, exceptions.ValidationError):
        detail = exc.detail if isinstance(exc.detail, dict) else {"non_field_errors": exc.detail}
        fields = {key: [str(m) for m in (msgs if isinstance(msgs, list) else [msgs])] for key, msgs in detail.items()}
        first = next(iter(fields.values()), ["Invalid input."])[0]
        response.data = {"error": {"code": "invalid", "message": first, "fields": fields}}
        return response

    detail = getattr(exc, "detail", str(exc))
    code = getattr(exc, "default_code", "error")
    if isinstance(detail, dict):  # simplejwt token errors: {"detail": ..., "code": ..., "messages": [...]}
        message = str(detail.get("detail", ""))
        code = detail.get("code", code)
    else:
        message = str(detail)
        code = getattr(detail, "code", None) or code
    response.data = {"error": {"code": str(code), "message": message}}
    return response
