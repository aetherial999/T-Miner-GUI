"""Локальная история начислений и активности по каналам.

Twitch не предоставляет публичный API истории баллов каналов, поэтому
майнер записывает события, которые видит сам: начисления из PubSub,
собранные сундуки, рейды, ставки и результаты прогнозов. Файлы лежат в
``data/history/<account_id>.jsonl`` и хранятся 45 дней.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from .paths import data_dir

logger = logging.getLogger(__name__)

_LOCK = threading.Lock()
RETENTION_DAYS = 45

REASON_LABELS: dict[str, str] = {
    "WATCH": "Просмотр",
    "WATCH_STREAK": "Серия просмотров",
    "CLAIM": "Бонусные сундуки",
    "RAID": "Рейды",
    "PREDICTION": "Прогнозы",
    "BOUNTY": "Задания",
    "COMMUNITY_EVENT": "События сообщества",
    "?": "Другое",
}


def history_dir() -> Path:
    return data_dir() / "history"


def _safe_id(account_id: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(account_id))
    return cleaned[:80] or "account"


def _history_path(account_id: str) -> Path:
    return history_dir() / f"{_safe_id(account_id)}.jsonl"


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def reason_label(reason: str) -> str:
    code = str(reason or "?").upper()
    return REASON_LABELS.get(code, code.title() if code != "?" else "Другое")


class HistoryStore:
    """Потокобезопасная дозапись истории одного аккаунта."""

    def __init__(self, account_id: str, *, session_start: float | None = None) -> None:
        self.account_id = str(account_id)
        self.path = _history_path(self.account_id)
        self.session_start = float(session_start if session_start is not None else time.time())

    def begin_session(self, session_start: float) -> None:
        self.session_start = float(session_start)
        self.prune()

    def prune(self, *, max_age_days: int = RETENTION_DAYS) -> None:
        """Удалить записи старше срока хранения, чтобы файл не рос бесконечно."""
        path = self.path
        try:
            if not path.exists():
                return
            cutoff = time.time() - max_age_days * 86400
            kept: list[str] = []
            removed = False
            for line in path.read_text(encoding="utf-8").splitlines():
                text = line.strip()
                if not text:
                    continue
                try:
                    record = json.loads(text)
                except ValueError:
                    removed = True
                    continue
                if not isinstance(record, dict):
                    removed = True
                    continue
                ts = record.get("ts")
                if isinstance(ts, (int, float)) and float(ts) >= cutoff:
                    kept.append(text)
                else:
                    removed = True
            if not removed:
                return
            tmp = path.with_name(path.name + f".tmp-{os.getpid()}")
            tmp.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
            os.replace(tmp, path)
        except OSError as exc:
            logger.debug("Не удалось очистить историю %s: %s", path, exc)

    def _write(self, kind: str, login: str, **fields: Any) -> None:
        record: dict[str, Any] = {
            "ts": round(time.time(), 3),
            "session": round(self.session_start, 3),
            "kind": kind,
            "login": str(login or ""),
        }
        record.update({key: value for key, value in fields.items() if value is not None})
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with _LOCK:
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(line)
        except OSError as exc:
            logger.debug("Не удалось записать историю %s: %s", self.path, exc)

    def points(self, login: str, amount: int, reason: str) -> None:
        self._write("points", login, amount=_as_int(amount), reason=str(reason or "?"))

    def claim(self, login: str, amount: int) -> None:
        self._write("claim", login, amount=_as_int(amount))

    def raid(self, login: str, target: str) -> None:
        self._write("raid", login, target=str(target or ""))

    def prediction_bet(
        self, login: str, event_id: str, amount: int, title: str, outcome: str
    ) -> None:
        self._write(
            "prediction_bet",
            login,
            event_id=str(event_id or ""),
            amount=_as_int(amount),
            title=str(title or ""),
            outcome=str(outcome or ""),
        )

    def prediction_result(
        self, login: str, event_id: str, amount: int, result: str, title: str
    ) -> None:
        self._write(
            "prediction_result",
            login,
            event_id=str(event_id or ""),
            amount=_as_int(amount),
            result=str(result or ""),
            title=str(title or ""),
        )


def load_records(account_id: str) -> list[dict[str, Any]]:
    """Прочитать историю аккаунта. Повреждённые строки пропускаются."""
    path = _history_path(account_id)
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            text = line.strip()
            if not text:
                continue
            try:
                record = json.loads(text)
            except ValueError:
                continue
            if isinstance(record, dict):
                records.append(record)
    except OSError as exc:
        logger.debug("Не удалось прочитать историю %s: %s", path, exc)
    return records


def latest_session_start(records: Iterable[dict[str, Any]]) -> float | None:
    values = [
        float(record["session"])
        for record in records
        if isinstance(record.get("session"), (int, float))
    ]
    return max(values) if values else None


def aggregate_channel(
    records: Iterable[dict[str, Any]], login: str, since: float = 0.0
) -> dict[str, Any]:
    """Свернуть события канала за период в показатели для окна статистики."""
    wanted = str(login or "").lower()
    by_reason: Counter[str] = Counter()
    points_total = 0
    points_events = 0
    claims = 0
    claim_points = 0
    raids = 0
    bets = 0
    bet_stake = 0
    prediction_ids: set[str] = set()
    wins = 0
    losses = 0
    prediction_points = 0

    for record in records:
        if str(record.get("login") or "").lower() != wanted:
            continue
        ts = record.get("ts")
        if not isinstance(ts, (int, float)) or float(ts) < since:
            continue
        kind = str(record.get("kind") or "")
        amount = _as_int(record.get("amount"))
        if kind == "points":
            points_total += amount
            points_events += 1
            by_reason[str(record.get("reason") or "?").upper()] += amount
        elif kind == "claim":
            claims += 1
            claim_points += amount
        elif kind == "raid":
            raids += 1
        elif kind == "prediction_bet":
            bets += 1
            bet_stake += amount
            event_id = str(record.get("event_id") or "")
            if event_id:
                prediction_ids.add(event_id)
        elif kind == "prediction_result":
            result = str(record.get("result") or "").upper()
            if result == "WIN":
                wins += 1
            elif result in ("LOSE", "LOSS", "LOST"):
                losses += 1
            prediction_points += amount

    return {
        "points_total": points_total,
        "points_events": points_events,
        "points_by_reason": dict(by_reason),
        "claims": claims,
        "claim_points": claim_points,
        "raids": raids,
        "predictions": len(prediction_ids),
        "bets": bets,
        "bet_stake": bet_stake,
        "wins": wins,
        "losses": losses,
        "prediction_points": prediction_points,
    }


__all__ = [
    "HistoryStore",
    "REASON_LABELS",
    "aggregate_channel",
    "history_dir",
    "latest_session_start",
    "load_records",
    "reason_label",
]
