"""Telegram notifier: split, retry, outbox, composite, never raises."""

from __future__ import annotations

import json
from typing import Any

from orb_intraday_bot.config.settings import Settings
from orb_intraday_bot.runtime.notify import (
    CompositeNotifier,
    NullNotifier,
    ReplyRouter,
    TelegramNotifier,
    as_telegram_html,
    build_notifier,
    build_routed_notifier,
    send_reply,
    split_message,
)


def test_split_message_keeps_short_text() -> None:
    assert split_message("hello") == ["hello"]
    assert split_message("") == []


def test_split_message_breaks_on_newlines() -> None:
    text = ("line\n" * 900)
    parts = split_message(text, max_len=100)
    assert len(parts) > 1
    assert all(len(p) <= 100 for p in parts)
    assert "".join(parts).replace("\n", "") == text.replace("\n", "")


def test_split_message_hard_cuts_when_no_newline() -> None:
    text = "x" * 250
    parts = split_message(text, max_len=100)
    assert parts == ["x" * 100, "x" * 100, "x" * 50]


class _FakePost:
    def __init__(self, fails: int = 0) -> None:
        self.fails = fails
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.sleeps: list[float] = []

    def __call__(self, url: str, body: bytes) -> bytes:
        payload = json.loads(body.decode("utf-8"))
        self.calls.append((url, payload))
        if self.fails > 0:
            self.fails -= 1
            raise TimeoutError("slow")
        return b'{"ok":true}'

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)


def test_telegram_html_sets_parse_mode() -> None:
    fake = _FakePost()
    n = TelegramNotifier("tok", "42", post=fake, sleep=fake.sleep, async_outbox=False)
    n.send(as_telegram_html("<b>BUY</b>"))
    payload = fake.calls[0][1]
    assert payload["text"] == "<b>BUY</b>"
    assert payload["parse_mode"] == "HTML"
    assert payload["disable_web_page_preview"] is True


def test_telegram_send_posts_json_to_bot_api() -> None:
    fake = _FakePost()
    n = TelegramNotifier("tok", "42", post=fake, sleep=fake.sleep, async_outbox=False)
    n.send("hello")
    assert len(fake.calls) == 1
    url, payload = fake.calls[0]
    assert url.endswith("/bottok/sendMessage")
    assert payload == {"chat_id": "42", "text": "hello"}


def test_telegram_retries_then_succeeds() -> None:
    fake = _FakePost(fails=2)
    n = TelegramNotifier("tok", "42", post=fake, sleep=fake.sleep, async_outbox=False)
    n.send("retry me")
    assert len(fake.calls) == 3
    assert fake.sleeps == [0.5, 1.5]


def test_telegram_failure_never_raises() -> None:
    fake = _FakePost(fails=10)
    n = TelegramNotifier("tok", "42", post=fake, sleep=fake.sleep, async_outbox=False)
    n.send("will fail")   # must not raise
    assert len(fake.calls) == 3


def test_telegram_splits_long_messages() -> None:
    fake = _FakePost()
    n = TelegramNotifier("tok", "42", post=fake, sleep=fake.sleep, async_outbox=False)
    n.send("y" * 8000)
    assert len(fake.calls) >= 2
    assert all(len(p["text"]) <= 3900 for _, p in fake.calls)


def test_send_document_posts_csv_as_multipart() -> None:
    posted: list[tuple[str, bytes, str]] = []

    def capture(url: str, body: bytes, content_type: str) -> bytes:
        posted.append((url, body, content_type))
        return b'{"ok":true}'

    notifier = TelegramNotifier(
        "tok", "42", post=lambda _url, _body: b"{}", sleep=lambda _s: None,
        async_outbox=False, post_document=capture,
    )
    assert notifier.send_document("orb trades.csv", b"a,b\n1,2\n", "hello")
    url, body, content_type = posted[0]
    assert url.endswith("/bottok/sendDocument")
    assert content_type.startswith("multipart/form-data; boundary=")
    assert b'name="chat_id"' in body and b"\r\n42\r\n" in body
    assert b'filename="orb-trades.csv"' in body
    assert b"a,b\n1,2\n" in body and b"hello" in body


def test_send_document_failure_does_not_raise() -> None:
    def boom(_url: str, _body: bytes, _content_type: str) -> bytes:
        raise TimeoutError("slow")

    notifier = TelegramNotifier(
        "tok", "42", post=lambda _url, _body: b"{}", sleep=lambda _s: None,
        async_outbox=False, post_document=boom,
    )
    assert notifier.send_document("orb-trades.csv", b"x", "caption") is False


def test_send_document_uses_the_outbox() -> None:
    posted: list[bytes] = []

    def capture(_url: str, body: bytes, _content_type: str) -> bytes:
        posted.append(body)
        return b'{"ok":true}'

    notifier = TelegramNotifier(
        "tok", "42", post=lambda _url, _body: b"{}", sleep=lambda _s: None,
        async_outbox=True, post_document=capture,
    )
    assert notifier.send_document("orb-trades.csv", b"csv-body", "cap")
    notifier.close(timeout=2)
    assert posted and b"csv-body" in posted[0]


def test_null_notifier_cannot_send_a_file() -> None:
    assert NullNotifier().send_document("orb-trades.csv", b"x", "c") is False


def test_async_outbox_delivers_and_close_flushes() -> None:
    fake = _FakePost()
    n = TelegramNotifier("tok", "42", post=fake, sleep=fake.sleep, async_outbox=True)
    n.send("async")
    n.close(timeout=2.0)
    assert any(p["text"] == "async" for _, p in fake.calls)


def test_composite_fans_out_and_swallows_errors() -> None:
    good = _FakePost()
    bad_calls: list[str] = []

    class Boom:
        def send(self, text: str) -> None:
            bad_calls.append(text)
            raise RuntimeError("nope")

    CompositeNotifier(
        [TelegramNotifier("t", "1", post=good, sleep=good.sleep, async_outbox=False), Boom()]
    ).send("hi")
    assert good.calls and bad_calls == ["hi"]


def test_build_notifier_null_without_credentials() -> None:
    assert isinstance(build_notifier(Settings(), async_outbox=False), NullNotifier)


def test_format_telegram_http_error_hides_token() -> None:
    from urllib.error import URLError

    from orb_intraday_bot.runtime.notify import format_telegram_http_error, ssl_context

    err = URLError("CERTIFICATE_VERIFY_FAILED token=secret-token")
    text = format_telegram_http_error(err, "secret-token")
    assert "URLError" in text and "CERTIFICATE_VERIFY_FAILED" in text
    assert "secret-token" not in text
    assert ssl_context().cert_store_stats()["x509_ca"] > 0


def test_build_notifier_telegram_when_configured() -> None:
    from pydantic import SecretStr

    settings = Settings.model_construct(
        telegram_bot_token=SecretStr("abc"), telegram_chat_id="99", telegram_alert_chat_id=""
    )
    n = build_notifier(settings, async_outbox=False)
    assert isinstance(n, TelegramNotifier)
    assert n._chat_id == "99"


def test_alert_chat_id_strips_like_the_admin_chat() -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        TELEGRAM_CHAT_ID=' "42" ',
        TELEGRAM_ALERT_CHAT_ID=" -100555 ",
    )
    assert settings.telegram_chat_id == "42"
    assert settings.telegram_alert_chat_id == "-100555"
    blank = Settings(_env_file=None, TELEGRAM_ALERT_CHAT_ID="  ")  # type: ignore[call-arg]
    assert blank.telegram_alert_chat_id == ""


def test_unset_alert_chat_uses_the_admin_chat() -> None:
    from pydantic import SecretStr

    settings = Settings.model_construct(
        telegram_bot_token=SecretStr("abc"),
        telegram_chat_id="111",
        telegram_alert_chat_id="",
    )
    routed = build_routed_notifier(settings, async_outbox=False)
    assert isinstance(routed, TelegramNotifier)
    assert routed._chat_id == "111"


def test_alert_chat_is_separate_from_command_replies() -> None:
    from pydantic import SecretStr

    settings = Settings.model_construct(
        telegram_bot_token=SecretStr("abc"),
        telegram_chat_id="111",
        telegram_alert_chat_id="-100222",
    )
    routed = build_routed_notifier(settings, async_outbox=False)
    assert isinstance(routed, ReplyRouter)
    assert isinstance(routed._alerts, TelegramNotifier)
    assert isinstance(routed._admin, TelegramNotifier)
    assert routed._alerts._chat_id == "-100222"
    assert routed._admin._chat_id == "111"

    sent: list[tuple[str, str]] = []

    class Capture:
        def __init__(self, name: str) -> None:
            self.name = name

        def send(self, text: str) -> bool:
            sent.append((self.name, text))
            return True

        def send_document(self, filename: str, content: bytes, caption: str) -> bool:
            sent.append((self.name, filename))
            return True

    router = ReplyRouter(Capture("alert"), Capture("admin"))
    router.send("opened")
    send_reply(router, "limits")
    assert router.send_document("trades.csv", b"a", "cap") is True
    assert sent == [("alert", "opened"), ("admin", "limits"), ("admin", "trades.csv")]


def test_reply_falls_back_to_send_when_there_is_one_chat() -> None:
    class Plain:
        def __init__(self) -> None:
            self.messages: list[str] = []

        def send(self, text: str) -> bool:
            self.messages.append(text)
            return True

    plain = Plain()
    assert send_reply(plain, "hi") is True
    assert plain.messages == ["hi"]
    assert ReplyRouter(plain, plain).send_document("a.csv", b"a", "c") is False


def test_router_closes_both_chats() -> None:
    closed: list[float] = []

    class Closer:
        def send(self, text: str) -> bool:
            return True

        def close(self, timeout: float = 5.0) -> None:
            closed.append(timeout)

    class Silent:
        def send(self, text: str) -> bool:
            return True

    ReplyRouter(Closer(), Silent()).close(1.5)
    assert closed == [1.5]


def test_alert_chat_without_an_admin_chat_drops_replies() -> None:
    from pydantic import SecretStr

    settings = Settings.model_construct(
        telegram_bot_token=SecretStr("abc"),
        telegram_chat_id="",
        telegram_alert_chat_id="-100222",
    )
    routed = build_routed_notifier(settings, async_outbox=False)
    assert isinstance(routed, ReplyRouter)
    assert isinstance(routed._alerts, TelegramNotifier)
    assert routed._alerts._chat_id == "-100222"
    assert isinstance(routed._admin, NullNotifier)
