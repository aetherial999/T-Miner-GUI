from __future__ import annotations

from typing import Any

from miner.chat import ChatWatcher


class DummyWS:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.closed = False

    async def send_str(self, data: str) -> None:
        self.sent.append(data)

    async def close(self) -> None:
        self.closed = True


def _watcher(mentions: list[dict[str, Any]]) -> ChatWatcher:
    return ChatWatcher(
        None,  # type: ignore[arg-type]
        "my_login",
        ["chan_one"],
        mentions.append,
        account_id="acc1",
    )


def _line(message: str, *, login: str = "friend", tags: str = "") -> str:
    base = f":{login}!{login}@{login}.tmi.twitch.tv PRIVMSG #chan_one :{message}"
    return f"@{tags} {base}" if tags else base


def test_mention_detected() -> None:
    mentions: list[dict[str, Any]] = []
    watcher = _watcher(mentions)
    import asyncio

    asyncio.run(
        watcher._handle_line(
            DummyWS(),
            _line("привет @My_Login, посмотри стрим", tags="display-name=Friend;tmi-sent-ts=1700000000000"),
        )
    )
    assert len(mentions) == 1
    item = mentions[0]
    assert item["login"] == "friend"
    assert item["channel"] == "chan_one"
    assert item["account_id"] == "acc1"
    assert "@My_Login" in item["message"]
    assert item["ts"] == 1700000000.0


def test_reply_to_me_is_mention() -> None:
    mentions: list[dict[str, Any]] = []
    watcher = _watcher(mentions)
    import asyncio

    asyncio.run(
        watcher._handle_line(
            DummyWS(),
            _line("ответ на сообщение", tags="reply-parent-user-login=my_login"),
        )
    )
    assert len(mentions) == 1


def test_plain_message_ignored_and_ping_pong() -> None:
    mentions: list[dict[str, Any]] = []
    watcher = _watcher(mentions)
    ws = DummyWS()
    import asyncio

    asyncio.run(watcher._handle_line(ws, _line("просто болтаю")))
    assert mentions == []
    asyncio.run(watcher._handle_line(ws, "PING :tmi.twitch.tv"))
    assert ws.sent == ["PONG :tmi.twitch.tv"]
