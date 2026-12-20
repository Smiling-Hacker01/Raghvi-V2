"""What the user's phone has allowed Raghvi to use, as the app reports it per request.

Some integrations live on the phone, not on the server. WhatsApp is read through Android
notification access, which only the phone can see, so the app sends its state with every
request in the ``X-Raghvi-Device-Access`` header, e.g. ``whatsapp_notifications=on``.

An older app sends nothing: then the state is unknown (None), never assumed.
"""

from contextvars import ContextVar

HEADER = "X-Raghvi-Device-Access"

device_access_ctx: ContextVar[dict[str, bool]] = ContextVar("device_access", default={})  # noqa: B039

_ON = {"on", "1", "true", "yes"}
_OFF = {"off", "0", "false", "no"}


def parse_device_access(header: str | None) -> dict[str, bool]:
    """``"whatsapp_notifications=on; other=off"`` -> ``{"whatsapp_notifications": True, ...}``.

    Unknown values are left out, so they read as "not reported".
    """
    access: dict[str, bool] = {}
    for part in (header or "").replace(",", ";").split(";"):
        key, _, value = part.partition("=")
        key, value = key.strip().lower(), value.strip().lower()
        if key and value in _ON:
            access[key] = True
        elif key and value in _OFF:
            access[key] = False
    return access


def device_allows(feature: str) -> bool | None:
    """True/False as the phone reported it for this request, None if it didn't say."""
    return device_access_ctx.get().get(feature)
