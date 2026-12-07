import asyncio
import httpx
from cryptography.fernet import Fernet, InvalidToken
from hashlib import sha256
from base64 import urlsafe_b64encode
import ipaddress
import os
import socket
import uuid
from urllib.parse import urlparse

from app.config import settings
from app.models import Tahfiz


def _cipher() -> Fernet:
    key = urlsafe_b64encode(sha256(settings.INTEGRATION_ENCRYPTION_KEY.encode()).digest())
    return Fernet(key)


def encrypt_secret(value: str) -> str:
    return _cipher().encrypt(value.encode()).decode()


def decrypt_secret(value: str | None) -> str:
    if not value:
        return ""
    try:
        return _cipher().decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise RuntimeError("تعذر قراءة مفتاح التكامل المحفوظ") from exc


def tenant_whatsend_config(tahfiz: Tahfiz) -> tuple[str, str, str]:
    """Return tenant URL, groups URL and API key.

    Global values remain a migration fallback for the original installation.
    Newly configured tenants always use their own encrypted key.
    """
    api_url = tahfiz.whatsend_api_url or settings.WHATSEND_API_URL
    groups_url = tahfiz.whatsend_groups_url or settings.WHATSEND_API_GROUPS_URL
    if not groups_url:
        groups_url = api_url.rsplit("/", 1)[0] + "/groups"
    api_key = decrypt_secret(tahfiz.whatsend_api_key_encrypted) or settings.WHATSEND_API_KEY
    return api_url, groups_url, api_key


def _is_production() -> bool:
    return settings.APP_ENV.lower() == "production" or bool(os.getenv("FLY_APP_NAME"))


def _validate_resolved_addresses(addresses: set[str]) -> None:
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global:
            raise ValueError("عنوان خدمة WhatSend يجب ألا يشير إلى شبكة داخلية")


async def validate_whatsend_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ({"https"} if _is_production() else {"http", "https"}):
        raise ValueError("رابط WhatSend يجب أن يستخدم HTTPS")
    if parsed.username or parsed.password or not parsed.hostname:
        raise ValueError("رابط WhatSend غير صالح")

    hostname = parsed.hostname.lower().rstrip(".")
    if hostname not in settings.whatsend_allowed_hosts:
        raise ValueError("مضيف WhatSend غير مسموح")

    if not _is_production() and hostname in {"localhost", "127.0.0.1", "::1"}:
        return url

    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        loop = asyncio.get_running_loop()
        records = await loop.run_in_executor(
            None,
            lambda: socket.getaddrinfo(hostname, parsed.port or 443, type=socket.SOCK_STREAM),
        )
        addresses = {record[4][0] for record in records}
    else:
        addresses = {str(literal)}
    _validate_resolved_addresses(addresses)
    return url


def whatsend_media_url(api_url: str, groups_url: str = "") -> str:
    """WhatSend's media endpoint is <base>/api/send/media, next to <base>/api/send and <base>/api/groups.

    Tenants save URLs in different shapes (full send URL, bare host, or only a full groups URL),
    so derive it from whichever saved URL reveals the API prefix.
    """
    api_url = api_url.rstrip("/")
    if urlparse(api_url).path.endswith("/send"):
        return f"{api_url}/media"
    groups_url = groups_url.rstrip("/")
    if urlparse(groups_url).path.endswith("/groups"):
        return f"{groups_url.removesuffix('/groups')}/send/media"
    parsed = urlparse(api_url)
    return f"{parsed.scheme}://{parsed.netloc}/api/send/media"


async def send_whatsend_group_image(tahfiz: Tahfiz, group_id: str, image: bytes, filename: str,
                                    caption: str = "", idempotency_key: str | None = None) -> None:
    if not tahfiz.whatsend_enabled:
        raise ValueError("تكامل واتساب غير مفعّل")
    api_url, groups_url, api_key = tenant_whatsend_config(tahfiz)
    if not api_key:
        raise RuntimeError("مفتاح WhatSend API غير مضبوط")
    media_url = whatsend_media_url(api_url, groups_url)
    await validate_whatsend_url(media_url)
    # WhatSend's WhatsApp provider rejects sends without a key; callers pass a stable one when a
    # retry must not double-post (the daily schedule), otherwise every send gets a fresh key.
    headers = {"Authorization": f"Bearer {api_key}", "Idempotency-Key": idempotency_key or f"zamzam-{uuid.uuid4().hex}"}
    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(media_url, headers=headers, data={"group_id": group_id, "caption": caption},
                                 files={"file": (filename, image, "image/jpeg")})
        resp.raise_for_status()


async def send_whatsend_group_message(tahfiz: Tahfiz, group_id: str, message: str, *,
                                      idempotency_key: str | None = None) -> None:
    if not tahfiz.whatsend_enabled:
        raise ValueError("تكامل واتساب غير مفعّل")
    api_url, _, api_key = tenant_whatsend_config(tahfiz)
    if not api_key:
        raise RuntimeError("مفتاح WhatSend API غير مضبوط")
    await validate_whatsend_url(api_url)
    headers = {"Authorization": f"Bearer {api_key}"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            api_url,
            headers=headers,
            json={"group_id": group_id, "message": message},
        )
        resp.raise_for_status()
