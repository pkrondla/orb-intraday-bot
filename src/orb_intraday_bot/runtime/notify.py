"""Alerts. Optional Telegram, never able to stop or slow the bot.

Telegram is off unless TELEGRAM_BOT_TOKEN and a chat id are set. Trade alerts use
TELEGRAM_ALERT_CHAT_ID when it is set, and TELEGRAM_CHAT_ID otherwise. Command replies always
use TELEGRAM_CHAT_ID. A failed send is logged and ignored. Sends go through a bounded outbox
so the trading loop never waits on the network.
"""

from __future__ import annotations

import json
import logging
import queue
import secrets
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from typing import Protocol

import certifi

from orb_intraday_bot.config.settings import Settings

log = logging.getLogger("orb.notify")
_TIMEOUT_SEC = 10
_MAX_LEN = 3900          # Telegram's limit is 4096 characters per message
_OUTBOX_SIZE = 200
_RETRIES = 3
_BACKOFF_SEC = (0.5, 1.5, 3.0)
# Prefix so send() stays a single string; stripped before the Bot API sees the text.
_HTML_PREFIX = "\x1eHTML\n"


def as_telegram_html(text: str) -> str:
    """Mark a message as Telegram HTML (bold / code). Other sends stay plain text."""
    return _HTML_PREFIX + text


class Notifier(Protocol):
    def send(self, text: str) -> bool: ...


class NullNotifier:
    def send(self, text: str) -> bool:
        return True

    def send_document(self, filename: str, content: bytes, caption: str) -> bool:
        return False


PostFunc = Callable[[str, bytes], bytes]
PostDocumentFunc = Callable[[str, bytes, str], bytes]
SleepFunc = Callable[[float], None]


@dataclass(frozen=True, slots=True)
class _FileJob:
    filename: str
    content: bytes
    caption: str


def encode_multipart(
    fields: dict[str, str],
    *,
    file_field: str,
    filename: str,
    content: bytes,
    content_type: str,
) -> tuple[bytes, str]:
    """A multipart body and its Content-Type, for Telegram sendDocument."""
    boundary = "orb" + secrets.token_hex(12)
    while boundary.encode() in content:
        boundary = "orb" + secrets.token_hex(12)
    blocks: list[bytes] = []
    for name, value in fields.items():
        blocks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode()
        )
    blocks.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode()
        + content
        + b"\r\n"
    )
    blocks.append(f"--{boundary}--\r\n".encode())
    return b"".join(blocks), f"multipart/form-data; boundary={boundary}"


def _document_filename(name: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in ".-_" else "-" for ch in name)
    return (cleaned or "orb-trades.csv")[-120:]


def ssl_context() -> ssl.SSLContext:
    """Windows urllib often fails Telegram TLS without certifi's CA bundle."""
    return ssl.create_default_context(cafile=certifi.where())


def _urllib_post(url: str, body: bytes) -> bytes:  # pragma: no cover - network
    return _urllib_post_typed(url, body, "application/json")


def _urllib_post_typed(url: str, body: bytes, content_type: str) -> bytes:  # pragma: no cover
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": content_type}, method="POST"
    )
    with urllib.request.urlopen(  # noqa: S310
        request, timeout=_TIMEOUT_SEC, context=ssl_context()
    ) as response:
        return bytes(response.read())


def format_telegram_http_error(exc: BaseException, token: str = "") -> str:
    """Describe a send/poll failure without the bot token."""
    if isinstance(exc, urllib.error.HTTPError):
        try:
            body = exc.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            body = ""
        text = f"HTTP {exc.code} {body}".rstrip()
    elif isinstance(exc, urllib.error.URLError):
        text = f"URLError {exc.reason}"
    else:
        text = f"{type(exc).__name__}: {exc}"
    return text.replace(token, "<token>") if token else text


def split_message(text: str, max_len: int = _MAX_LEN) -> list[str]:
    """Split a long message on newlines when possible, else hard-cut."""
    if len(text) <= max_len:
        return [text] if text else []
    parts: list[str] = []
    rest = text
    while rest:
        if len(rest) <= max_len:
            parts.append(rest)
            break
        cut = rest.rfind("\n", 0, max_len + 1)
        if cut < max_len // 2:
            cut = max_len
        parts.append(rest[:cut])
        rest = rest[cut:].lstrip("\n")
    return parts


class TelegramNotifier:
    """Sends via the Bot API. Never raises into the caller.

    When `async_outbox` is True (the default for live use), `send` enqueues the text and a
    background thread delivers it with retries. When False, delivery is synchronous (tests).
    """

    def __init__(
        self,
        token: str,
        chat_id: str,
        post: PostFunc = _urllib_post,
        sleep: SleepFunc = time.sleep,
        *,
        async_outbox: bool = True,
        post_document: PostDocumentFunc | None = None,
    ) -> None:
        self._token = token.strip()
        self._url = f"https://api.telegram.org/bot{self._token}/sendMessage"
        self._chat_id = chat_id
        self._post = post
        self._post_document = post_document or _urllib_post_typed
        self._sleep = sleep
        self._queue: queue.Queue[tuple[str, str | None] | _FileJob | None] = queue.Queue(
            maxsize=_OUTBOX_SIZE
        )
        self._thread: threading.Thread | None = None
        if async_outbox:
            self._thread = threading.Thread(
                target=self._worker, name="orb-telegram-outbox", daemon=True
            )
            self._thread.start()

    def send(self, text: str) -> bool:
        html = text.startswith(_HTML_PREFIX)
        body = text[len(_HTML_PREFIX):] if html else text
        mode = "HTML" if html else None
        ok = True
        for part in split_message(body):
            if self._thread is None:
                ok = self._deliver(part, mode) and ok
                continue
            try:
                self._queue.put_nowait((part, mode))
            except queue.Full:
                log.warning("Telegram outbox full; dropping a message")
                ok = False
        return ok

    def send_document(self, filename: str, content: bytes, caption: str) -> bool:
        """Send a file. Queued when the outbox is on, so the trading loop does not wait."""
        job = _FileJob(_document_filename(filename), content, caption[:1024])
        if self._thread is None:
            return self._deliver_document(job)
        try:
            self._queue.put_nowait(job)
        except queue.Full:
            log.warning("Telegram outbox full; dropping a file")
            return False
        return True

    def close(self, timeout: float = 5.0) -> None:
        """Flush the outbox (best effort) and stop the worker. Safe to call more than once."""
        if self._thread is None:
            return
        with suppress(queue.Full):
            self._queue.put(None, timeout=timeout)
        self._thread.join(timeout=timeout)
        self._thread = None

    def _worker(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            if isinstance(item, _FileJob):
                self._deliver_document(item)
                continue
            text, parse_mode = item
            self._deliver(text, parse_mode)

    def _deliver(self, text: str, parse_mode: str | None = None) -> bool:
        payload: dict[str, object] = {"chat_id": self._chat_id, "text": text}
        if parse_mode:
            payload["parse_mode"] = parse_mode
            payload["disable_web_page_preview"] = True
        body = json.dumps(payload).encode("utf-8")
        last_err: Exception | None = None
        for attempt in range(_RETRIES):
            try:
                self._post(self._url, body)
                return True
            except Exception as exc:        # never let an alert failure reach the trading loop
                last_err = exc
                if attempt < _RETRIES - 1:
                    self._sleep(_BACKOFF_SEC[min(attempt, len(_BACKOFF_SEC) - 1)])
        detail = format_telegram_http_error(last_err or RuntimeError("unknown"), self._token)
        log.warning("Telegram send failed after %s attempts: %s", _RETRIES, detail)
        return False

    def _deliver_document(self, job: _FileJob) -> bool:
        url = f"https://api.telegram.org/bot{self._token}/sendDocument"
        body, content_type = encode_multipart(
            {"chat_id": self._chat_id, "caption": job.caption},
            file_field="document",
            filename=job.filename,
            content=job.content,
            content_type="text/csv",
        )
        last_err: Exception | None = None
        for attempt in range(_RETRIES):
            try:
                self._post_document(url, body, content_type)
                return True
            except Exception as exc:        # never let an alert failure reach the trading loop
                last_err = exc
                if attempt < _RETRIES - 1:
                    self._sleep(_BACKOFF_SEC[min(attempt, len(_BACKOFF_SEC) - 1)])
        detail = format_telegram_http_error(last_err or RuntimeError("unknown"), self._token)
        log.warning("Telegram file send failed after %s attempts: %s", _RETRIES, detail)
        return False


class CompositeNotifier:
    """Fan out to several notifiers. Failures in one never stop the others."""

    def __init__(self, notifiers: Sequence[Notifier]) -> None:
        self._notifiers = list(notifiers)

    def send(self, text: str) -> bool:
        ok = True
        for notifier in self._notifiers:
            try:
                ok = notifier.send(text) and ok
            except Exception as exc:
                ok = False
                log.warning(
                    "CompositeNotifier: %s failed: %s", type(notifier).__name__, type(exc).__name__
                )
        return ok

    def send_document(self, filename: str, content: bytes, caption: str) -> bool:
        ok = False
        for notifier in self._notifiers:
            send = getattr(notifier, "send_document", None)
            if not callable(send):
                continue
            try:
                ok = bool(send(filename, content, caption)) or ok
            except Exception as exc:
                log.warning(
                    "CompositeNotifier: %s failed: %s", type(notifier).__name__, type(exc).__name__
                )
        return ok


class ReplyRouter:
    """Trade alerts on one chat, command replies and files on the admin chat."""

    def __init__(self, alerts: Notifier, admin: Notifier) -> None:
        self._alerts = alerts
        self._admin = admin

    def send(self, text: str) -> bool:
        return self._alerts.send(text)

    def reply(self, text: str) -> bool:
        return self._admin.send(text)

    def send_document(self, filename: str, content: bytes, caption: str) -> bool:
        send = getattr(self._admin, "send_document", None)
        if not callable(send):
            return False
        return bool(send(filename, content, caption))

    def close(self, timeout: float = 5.0) -> None:
        for notifier in (self._alerts, self._admin):
            close = getattr(notifier, "close", None)
            if callable(close):
                close(timeout)


def send_reply(notifier: Notifier, text: str) -> bool:
    """Command and operator text. A router posts it to the admin chat."""
    reply = getattr(notifier, "reply", None)
    if callable(reply):
        return bool(reply(text))
    return bool(notifier.send(text))


def _telegram_token(settings: Settings) -> str:
    return settings.telegram_bot_token.get_secret_value().strip()


def _admin_chat(settings: Settings) -> str:
    return settings.telegram_chat_id.strip()


def _alert_chat(settings: Settings) -> str:
    """Alert channel when set, otherwise the admin chat."""
    return settings.telegram_alert_chat_id.strip() or _admin_chat(settings)


def build_notifier(settings: Settings, *, async_outbox: bool = False) -> Notifier:
    """Trade alerts. CLI is sync; the serve loop passes async_outbox=True."""
    token = _telegram_token(settings)
    chat = _alert_chat(settings)
    if token and chat:
        return TelegramNotifier(token, chat, async_outbox=async_outbox)
    return NullNotifier()


def build_admin_notifier(
    settings: Settings,
    *,
    async_outbox: bool = False,
    alerts: Notifier | None = None,
) -> Notifier:
    """Command replies. The same object as `alerts` when both chats are one chat."""
    admin = _admin_chat(settings)
    if alerts is not None and admin == _alert_chat(settings):
        return alerts
    token = _telegram_token(settings)
    if token and admin:
        return TelegramNotifier(token, admin, async_outbox=async_outbox)
    return NullNotifier()


def build_routed_notifier(settings: Settings, *, async_outbox: bool = False) -> Notifier:
    """Alerts and replies. One notifier when TELEGRAM_ALERT_CHAT_ID is unset or equal."""
    alerts = build_notifier(settings, async_outbox=async_outbox)
    admin = build_admin_notifier(settings, async_outbox=async_outbox, alerts=alerts)
    if admin is alerts:
        return alerts
    log.info(
        "Telegram alerts go to chat %s; command replies stay on chat %s",
        _alert_chat(settings),
        _admin_chat(settings),
    )
    return ReplyRouter(alerts, admin)
