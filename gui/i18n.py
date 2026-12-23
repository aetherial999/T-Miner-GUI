"""Переключение языка интерфейса RU/EN без перезапуска.

Строки исходного интерфейса написаны по-русски. Этот модуль перехватывает
установку текста у виджетов и подставляет английский перевод, если выбран
английский язык. Русский остаётся исходным языком, поэтому при переключении
обратно ничего не теряется.

Полный перевод не затрагивает содержимое журнала, имена аккаунтов и каналов,
сообщения чата и другие пользовательские данные.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QMenu,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QWidget,
)

LanguageChanged = Callable[[], None]

_current = "ru"
_installed = False
_listeners: list[LanguageChanged] = []

_SOURCE_TEXT = "tms_source_text"
_SOURCE_TITLE = "tms_source_title"
_SOURCE_TOOLTIP = "tms_source_tooltip"
_SOURCE_PLACEHOLDER = "tms_source_placeholder"
_SOURCE_SUFFIX = "tms_source_suffix"
_SOURCE_SPECIAL = "tms_source_special"
_SOURCE_HEADERS = "tms_source_headers"
_SOURCE_MENU = "tms_source_menu"
_NO_TRANSLATE = "tms_no_translate"
_ITEM_SOURCE = int(Qt.ItemDataRole.UserRole) + 701
_ACTION_SOURCE = "tms_source_text"


def current_language() -> str:
    return _current


def tr(text: str) -> str:
    """Переводит строку на текущий язык интерфейса."""
    if _current == "ru" or not text:
        return text
    return _translate(text)


def tr_log(message: str) -> str:
    """Переводит строку журнала для показа в интерфейсе.

    Исходное сообщение остаётся в буфере и в файле лога, поэтому при смене
    языка журнал можно перерисовать без потери данных. Traceback и содержимое
    сообщений пользователей не переводятся.
    """
    if _current == "ru" or not message:
        return message
    first, separator, rest = message.partition("\n")
    translated = _translate_log_line(first)
    return translated + (separator + rest if separator else "")


def on_language_changed(callback: LanguageChanged) -> None:
    if callback not in _listeners:
        _listeners.append(callback)


def set_language(language: str) -> None:
    global _current
    value = "en" if str(language).lower().startswith("en") else "ru"
    if value == _current:
        return
    _current = value
    for callback in list(_listeners):
        try:
            callback()
        except Exception:  # noqa: BLE001 - смена языка не должна ломать окно
            pass
    retranslate_all()


def _translate(text: str) -> str:
    exact = _EN.get(text)
    if exact is not None:
        return exact
    for pattern, replacement in _PATTERNS:
        match = pattern.match(text)
        if match is None:
            continue
        if callable(replacement):
            return replacement(match)
        return match.expand(replacement)
    return text


def _no_translate(widget: QWidget) -> bool:
    try:
        return bool(widget.property(_NO_TRANSLATE))
    except Exception:  # noqa: BLE001
        return False


def _translate_action_list(text: str) -> str:
    parts: list[str] = []
    for part in text.split(", "):
        name, separator, value = part.partition(": ")
        name = _EN.get(name, name)
        if separator:
            value = {"вкл": "on", "выкл": "off"}.get(value, value)
            parts.append(f"{name}: {value}")
        else:
            parts.append(name)
    return ", ".join(parts)


def _translate_channels_word(word: str) -> str:
    return "channel" if word == "канал" else "channels"


def _translate_mode(mode: str) -> str:
    return _EN.get(mode, mode)


def _sidebar_tooltip(match: re.Match[str]) -> str:
    name, mode, count, active = match.groups()
    text = f"{name}\n{_translate_mode(mode)}\nchannels: {count}"
    if active:
        text += f"\nNow watching: {active}"
    return text


def _account_confirm(match: re.Match[str]) -> str:
    name, count, word = match.groups()
    return (
        f'Delete account "{name}" and {count} {_translate_channels_word(word)}?'
        "\n\nOAuth token and channel settings will be deleted."
    )


def _account_tooltip(match: re.Match[str]) -> str:
    login, count, word, mode = match.groups()
    return (
        f"{login}  ·  {count} {_translate_channels_word(word)}  ·  "
        f"{_translate_mode(mode)}"
    )


def _account_tooltip_no_login(match: re.Match[str]) -> str:
    count, word, mode = match.groups()
    return (
        f"{count} {_translate_channels_word(word)}  ·  "
        f"{_translate_mode(mode)}"
    )


def _status_dot(match: re.Match[str]) -> str:
    value = match.group(1)
    return f"Status: {'live' if value == 'в эфире' else 'offline'}"


def _priority_label(match: re.Match[str]) -> str:
    value, total = match.groups()
    return f"{value} ★ ({total} of 5)"


def _priority_status(match: re.Match[str]) -> str:
    label, count = match.groups()
    return f"Priority {_translate(label)} — channels: {count}"


def _action_status(match: re.Match[str]) -> str:
    action, state, count = match.groups()
    state = "enabled" if state == "включено" else "disabled"
    return f"{_EN.get(action, action)}: {state} for channels: {count}"


def _action_editor_state(match: re.Match[str]) -> str:
    state, scope = match.groups()
    state = "enabled" if state == "включено" else "disabled"
    scope = "global default" if scope == "как в общих" else "account default"
    return f"{state} · {scope}"


def _error_config(match: re.Match[str]) -> str:
    return f"{match.group(1)}\n\nA new configuration will be created."


def _account_html(match: re.Match[str]) -> str:
    display, login, mode = match.groups()
    return (
        f"Account: <b>{display}</b> (@{login}).<br>"
        f"{_translate(mode)}<br><br>You can start the miner."
    )


def _auth_error(match: re.Match[str]) -> str:
    return (
        f"{match.group(1)}\n\nCopy a fresh cookie auth-token from twitch.tv "
        "and update the account."
    )


def _signed_in(match: re.Match[str]) -> str:
    display, login = match.groups()
    return f'Signed in: {display} (@{login}). Press "Save".'


def _token_ok_limited(match: re.Match[str]) -> str:
    display, login = match.groups()
    return (
        f"Token works: {display} (@{login}). Balance, statuses, watching and passive "
        "watch points work. Bonuses, predictions, raids and drops do not work: use "
        '"Sign in via Twitch (code)" for them.'
    )


def _token_ok_full(match: re.Match[str]) -> str:
    display, login = match.groups()
    return (
        f"Token works: {display} (@{login}). Everything works: balance, watching, "
        "bonuses, predictions, raids and drops."
    )


def _stats_period(match: re.Match[str]) -> str:
    label, events = match.groups()
    return f"{_translate(label)} · events: {events}"


def _bonus_message(match: re.Match[str]) -> str:
    groups = match.groups()
    points, target = groups[0], groups[1]
    balance = groups[2] if len(groups) > 2 else ""
    text = f"+{points} points on {target}"
    if balance:
        text += f", balance {balance}"
    return text


def _mention_message(match: re.Match[str]) -> str:
    user, channel, message = match.groups()
    return f"Mention from @{user} in #{channel}: {message}"


def _prediction_bet(match: re.Match[str]) -> str:
    return f"{match.group(1)} points"


def _settings_level(match: re.Match[str]) -> str:
    return f"Settings saved; {_translate(match.group(1))}"


def _wins_losses(match: re.Match[str]) -> str:
    wins, losses = match.groups()
    win_word = "win" if wins == "1" else "wins"
    loss_word = "loss" if losses == "1" else "losses"
    return f"{wins} {win_word} · {losses} {loss_word}"


def _unrecognized(match: re.Match[str]) -> str:
    return f"Could not recognize:\n{match.group(1)}"


_EN: dict[str, str] = {
    # --- общее -------------------------------------------------------------
    "Готово": "Ready",
    "Автосохранение включено": "Autosave enabled",
    "Аккаунты": "Accounts",
    "АККАУНТЫ": "ACCOUNTS",
    "Аккаунт": "Account",
    "нет данных": "no data",
    "Нужно обновить токен": "Token needs updating",
    "Ошибка подключения": "Connection error",
    "Добавить аккаунт": "Add account",
    "Токены шифруются Windows · настройки внутри приложения": "Tokens are encrypted by Windows · settings are inside the app",
    "Проверить токен": "Check token",
    "Редактировать аккаунт…": "Edit account…",
    "Сбросить действия аккаунта": "Reset account actions",
    "Вернуть «Как в общих настройках» для всех действий аккаунта": "Reset all account actions to global defaults",
    "Удалить аккаунт…": "Delete account…",
    "вход через Twitch (код)": "Twitch sign-in (code)",
    "токен из браузера": "browser token",
    "вход по коду": "code sign-in",
    "Как в общих": "Global default",
    "Как у аккаунта": "Account default",
    "Как у аккаунта (сбросить)": "Account default (reset)",
    "Вкл": "On",
    "Выкл": "Off",
    "принудительно включено": "forced on",
    "принудительно выключено": "forced off",
    "Статус": "Status",
    "Категория": "Category",
    "Зрителей": "Viewers",
    "Действия": "Actions",
    "Неудачных попыток бонуса подряд": "Failed bonus attempts in a row",
    "из 5 — смотрим в первую очередь": "of 5 — watched first",
    "повтор через": "retry in",
    "вкл": "on",
    "выкл": "off",
    "офлайн": "offline",
    "мин": "min",
    "с": "s",
    "да": "yes",
    "нет": "no",
    " (сейчас: включено)": " (now: enabled)",
    " (сейчас: выключено)": " (now: disabled)",
    "Наследовать настройку более высокого уровня": "Inherit the higher-level setting",
    "Автоматически забирать бонусные сундуки": "Automatically claim bonus chests",
    "Симулировать просмотр и получать пассивные баллы": "Simulate watching to earn passive points",
    "Делать ставки в прогнозах каналов за баллы": "Bet channel points on channel predictions",
    "Присоединяться к рейдам стримера (+250 баллов)": "Join streamer raids (+250 points)",
    "Собирать Twitch Drops на каналах с активными кампаниями": "Earn Twitch Drops on channels with active campaigns",
    "Принудительно включить действие на этом уровне": "Force this action on at this level",
    "Принудительно выключить действие на этом уровне": "Force this action off at this level",
    "Сейчас смотрю: ": "Now watching: ",
    "Баллы канала": "Channel points",
    "Аккаунт активен": "Account is active",
    "Запуск или смена сессии": "Starting or rotating session",
    "Ошибка аккаунта — подробности в журнале": "Account error — see the log for details",
    "Аккаунт включён, но майнер не запущен": "Account enabled, but the miner is not running",
    "Аккаунт выключен": "Account disabled",
    "● Остановлен": "● Stopped",
    "● Запускается…": "● Starting…",
    "● Работает": "● Running",
    "● Останавливается…": "● Stopping…",
    "● Ошибка": "● Error",
    # --- заголовок и главный экран -----------------------------------------
    "Бонусы · прогнозы · рейды · дропсы · просмотр — под контролем": "Bonuses · predictions · raids · drops · watching — under control",
    "Упоминания": "Mentions",
    "Кто, когда и где упомянул вас в чате": "Who mentioned you in chat, when and where",
    "Запустить": "Start",
    "Остановить": "Stop",
    "Настройки": "Settings",
    "Баланс": "Balance",
    "БАЛАНС": "BALANCE",
    "БОНУСЫ": "BONUSES",
    "ПРОСМОТР": "WATCH",
    "РЕЙДЫ": "RAIDS",
    "КАНАЛЫ": "CHANNELS",
    "СТАВКИ": "BETS",
    "ПРОГНОЗЫ": "PREDICTIONS",
    "ДРОПСЫ": "DROPS",
    "Бонусы": "Bonuses",
    "Просмотр": "Watch",
    "Рейды": "Raids",
    "Прогнозы": "Predictions",
    "Дропсы": "Drops",
    "Ставки": "Bets",
    "Каналы": "Channels",
    "по выбранному аккаунту": "for the selected account",
    "за текущий запуск": "this run",
    "0 мин": "0 min",
    "0 сессий": "0 sessions",
    "0 баллов за рейды": "0 raid points",
    "в эфире": "live",
    "Добавьте аккаунт, чтобы начать": "Add an account to get started",
    "Списком": "Bulk add",
    "Канал": "Channel",
    "Поиск канала…": "Search channels…",
    "Сортировка списка стримеров": "Sort channels",
    "Сначала в эфире": "Live first",
    "По приоритету": "By priority",
    "По имени": "By name",
    "По баллам": "By points",
    "По просмотру": "By watch time",
    "Обновить статусы и балансы": "Refresh statuses and balances",
    "Показать окно": "Show window",
    "Запустить майнер": "Start miner",
    "Остановить майнер": "Stop miner",
    "Выход": "Quit",
    "Запуск…": "Starting…",
    "Запуск майнера": "Starting the miner",
    "Запускаю майнер…": "Starting the miner…",
    "Остановка майнера по команде пользователя": "Stopping the miner on user request",
    "Останавливаю майнер…": "Stopping the miner…",
    "Майнер работает": "Miner is running",
    "Остановлен": "Stopped",
    "Майнер не запущен": "Miner is not running",
    "Сначала запустите майнер": "Start the miner first",
    "Ошибка запуска": "Startup error",
    "Майнер остановлен": "Miner stopped",
    "Не удалось запустить майнер. Подробности в журнале.": "Could not start the miner. See the log for details.",
    "Обновляю статусы и балансы…": "Refreshing statuses and balances…",
    "Настройки сохранены": "Settings saved",
    "Настройки сохранены; изменения применятся после перезапуска": "Settings saved; changes will apply after restarting the miner",
    "применятся после перезапуска майнера": "will apply after restarting the miner",
    "Нечего запускать": "Nothing to start",
    "Добавьте аккаунт с OAuth-токеном и хотя бы одним включённым каналом.": "Add an account with an OAuth token and at least one enabled channel.",
    "Нет токена": "No token",
    "У этого аккаунта не указан OAuth-токен.": "This account has no OAuth token.",
    "Токен действителен": "Token is valid",
    "Токен отклонён": "Token rejected",
    "Токен не прошёл проверку": "Token check failed",
    "Баланс, просмотр, бонусы, прогнозы, рейды и дропсы.": "Balance, watching, bonuses, predictions, raids and drops.",
    "Работают баланс, просмотр и пассивные баллы. Бонусы, прогнозы, рейды и дропсы — только после входа по коду.": "Balance, watching and passive points work. Bonuses, predictions, raids and drops require code sign-in.",
    "Бонусный сундук получен": "Bonus chest claimed",
    "Бонус получен: ": "Bonus claimed: ",
    "Приложение свёрнуто в трей и продолжает работать.": "The app is minimized to tray and keeps running.",
    "Майнер ещё работает. Остановить его и выйти?": "The miner is still running. Stop it and quit?",
    "Остановите майнер, чтобы изменить аккаунты, каналы, действия или прокси. Приоритет просмотра можно менять на ходу.": "Stop the miner to change accounts, channels, actions or proxy. Watch priority can be changed on the fly.",
    "Удалить аккаунт": "Delete account",
    "Удалить канал": "Delete channel",
    "Ошибка сохранения": "Save error",
    "Конфигурация": "Configuration",
    "Не удалось сохранить конфигурацию: %s": "Could not save the configuration: %s",
    # --- таблица каналов ----------------------------------------------------
    "КАНАЛ": "CHANNEL",
    "ПРИОРИТЕТ": "PRIORITY",
    "СТАТУС": "STATUS",
    "БАЛЛЫ": "POINTS",
    "ПРОСМОТР": "WATCH",
    "ДЕЙСТВИЯ": "ACTIONS",
    "Выключен": "Disabled",
    "Не найден": "Not found",
    "Ошибка": "Error",
    "В эфире": "Live",
    "Офлайн": "Offline",
    "▶ идёт": "▶ watching",
    "Ошибка бонуса": "Bonus error",
    "Последняя ошибка": "Last error",
    "Отслеживается": "Followed",
    "Подписан": "Subscribed",
    "доступны": "available",
    "(действие «Дропсы» выключено)": "(Drops action is disabled)",
    "Twitch Drops": "Twitch Drops",
    "Каналы не добавлены": "No channels added",
    "Добавьте каналы Twitch, чтобы собирать бонусные сундуки и баллы за просмотр.": "Add Twitch channels to collect bonus chests and watch points.",
    "Добавить канал": "Add channel",
    "Добро пожаловать": "Welcome",
    "Добавьте аккаунт Twitch: вставьте OAuth-токен и список каналов. Всё настроится прямо здесь, без файлов и консоли.": "Add a Twitch account: paste an OAuth token and a channel list. Everything is configured right here, no files or console.",
    "В аккаунте нет каналов": "No channels in this account",
    "Добавьте хотя бы один канал — по одному или сразу списком. Для каждого канала можно указать заметку и приоритет просмотра.": "Add at least one channel — one by one or in bulk. Each channel can have a note and watch priority.",
    "Добавить канал…": "Add channel…",
    "Добавить списком…": "Add in bulk…",
    "Обычный": "Normal",
    "1 ★ — низкий": "1 ★ — low",
    "5 ★ — максимальный": "5 ★ — maximum",
    "Переопределить действие для выбранных каналов": "Override the action for selected channels",
    "Снять принудительное включение (выключить для выбранных каналов)": "Remove the forced override (disable for selected channels)",
    "Статистика канала…": "Channel statistics…",
    "Баллы, начисления, прогнозы и ставки за период": "Points, events, predictions and bets for the period",
    "Проверить бонус сейчас": "Check bonus now",
    "Сразу проверить этот канал и забрать сундук, если он есть. Обычно бонусы собираются автоматически.": "Check this channel now and claim the chest if available. Bonuses are usually collected automatically.",
    "Обновить канал": "Refresh channel",
    "Редактировать…": "Edit…",
    "Приоритет просмотра": "Watch priority",
    "Действия канала": "Channel actions",
    "Копировать логин": "Copy login",
    "Открыть на Twitch": "Open on Twitch",
    "Удалить…": "Delete…",
    # --- журнал -------------------------------------------------------------
    "Все сообщения": "All messages",
    "INFO и выше": "INFO and above",
    "Только предупреждения": "Warnings only",
    "Только ошибки": "Errors only",
    "ЖУРНАЛ": "LOG",
    "Журнал выбранного аккаунта или системные сообщения": "Log of the selected account or system messages",
    "Поиск по журналу…": "Search the log…",
    "Очистить этот журнал": "Clear this log",
    "Все аккаунты": "All accounts",
    "Системные сообщения": "System messages",
    # --- упоминания ---------------------------------------------------------
    "ВРЕМЯ": "TIME",
    "АККАУНТ": "ACCOUNT",
    "КАНАЛ": "CHANNEL",
    "КТО": "WHO",
    "СООБЩЕНИЕ": "MESSAGE",
    "Упоминания в чате": "Chat mentions",
    "Пока пусто — как только вас упомянут, сообщение появится здесь.": "Nothing yet — a message will appear here as soon as someone mentions you.",
    "0 упоминаний": "0 mentions",
    "Открыть канал": "Open channel",
    "Очистить": "Clear",
    "Закрыть": "Close",
    "Двойной клик по строке открывает канал на Twitch. Показаны последние упоминания за текущий запуск.": "Double-click a row to open the channel on Twitch. The latest mentions from this run are shown.",
    # --- диалоги: вход, аккаунт, канал --------------------------------------
    "Сохранить": "Save",
    "Отмена": "Cancel",
    "Вход через Twitch": "Twitch sign-in",
    "Откройте twitch.tv/activate и введите код из этого окна. После подтверждения окно закроется автоматически.": "Open twitch.tv/activate and enter the code from this window. The window will close automatically after confirmation.",
    "1. Откройте страницу активации Twitch": "1. Open the Twitch activation page",
    "Открыть twitch.tv/activate": "Open twitch.tv/activate",
    "2. Введите этот код:": "2. Enter this code:",
    "Получаю код…": "Getting code…",
    "3. Подтвердите вход в аккаунте Twitch — токен подставится в форму автоматически.": "3. Confirm sign-in in your Twitch account — the token will be filled in automatically.",
    "Скопировать код": "Copy code",
    "Получить новый код": "Get a new code",
    "Запрашиваю код входа у Twitch…": "Requesting a sign-in code from Twitch…",
    "Код готов и скопирован в буфер обмена. Введите его на twitch.tv/activate и подтвердите вход.": "The code is ready and copied to the clipboard. Enter it at twitch.tv/activate and confirm.",
    "Вход выполнен!": "Signed in!",
    "Код скопирован в буфер обмена. Введите его на twitch.tv/activate.": "Code copied to the clipboard. Enter it at twitch.tv/activate.",
    "Редактировать аккаунт": "Edit account",
    "Токен хранится на этом компьютере и защищён Windows. Бонусы, прогнозы, рейды и дропсы работают в режиме «Войти через Twitch (код)».": "The token is stored on this computer and protected by Windows. Bonuses, predictions, raids and drops work with \"Sign in via Twitch (code)\".",
    "«Войти через Twitch (код)» — работают все действия. Токен из браузера — баланс, статусы, просмотр и пассивные баллы.": "\"Sign in via Twitch (code)\" — all actions work. Browser token — balance, statuses, watching and passive points.",
    "Например, основной аккаунт": "For example, main account",
    "Название": "Name",
    "cookie auth-token: баланс, просмотр, пассивные баллы": "cookie auth-token: balance, watching, passive points",
    "Показать": "Show",
    "Скрыть": "Hide",
    "Токен из браузера": "Browser token",
    "Войти через Twitch (код)": "Sign in via Twitch (code)",
    "Где взять токен?": "Where to get a token?",
    "http://user:pass@host:8080 — необязательно": "http://user:pass@host:8080 — optional",
    "Прокси аккаунта": "Account proxy",
    "Аккаунт активен": "Account enabled",
    "Активные действия аккаунта": "Account actions",
    "Способы входа": "Sign-in methods",
    "<b>Два способа входа</b><br><br><b>1. «Войти через Twitch (код)» — рекомендуется.</b><br>Работает всё: баланс, просмотр, пассивные баллы, <b>бонусы, прогнозы, рейды и дропсы</b>. Нажмите кнопку — откроется окно с кодом; откройте twitch.tv/activate и введите код — это нужно сделать один раз.<br><br><b>2. Токен из браузера (cookie auth-token).</b><br>Работают: баланс, статусы каналов, просмотр и <b>пассивные баллы за просмотр</b>.<br>Не работают: <b>бонусы, прогнозы, рейды и дропсы</b> — Twitch отклоняет эти действия.<br><br><b>Как скопировать токен из браузера</b><br>1. Войдите на <b>twitch.tv</b> в браузере.<br>2. Нажмите F12 → вкладка <b>Application</b> (или Storage).<br>3. Cookies → <b>https://www.twitch.tv</b>.<br>4. Скопируйте значение cookie <b>auth-token</b>.<br><br>Токен даёт полный доступ к аккаунту — никому его не передавайте. Здесь он хранится локально и шифруется средствами Windows.": "<b>Two sign-in methods</b><br><br><b>1. “Sign in via Twitch (code)” — recommended.</b><br>Everything works: balance, watching, passive points, <b>bonuses, predictions, raids and drops</b>. Click the button — a window with a code will open; open twitch.tv/activate and enter the code — this is needed once.<br><br><b>2. Browser token (cookie auth-token).</b><br>Works: balance, channel statuses, watching and <b>passive watch points</b>.<br>Does not work: <b>bonuses, predictions, raids and drops</b> — Twitch rejects these actions.<br><br><b>How to copy the token from the browser</b><br>1. Sign in to <b>twitch.tv</b> in your browser.<br>2. Press F12 → <b>Application</b> tab (or Storage).<br>3. Cookies → <b>https://www.twitch.tv</b>.<br>4. Copy the value of the <b>auth-token</b> cookie.<br><br>The token grants full access to the account — never share it. It is stored locally here and encrypted by Windows.",
    "Укажите логин канала.": "Enter a channel login.",
    "OAuth-токен не должен содержать пробелов. Скопируйте cookie auth-token целиком.": "The OAuth token must not contain spaces. Copy the whole auth-token cookie.",
    "В адресе прокси не указан хост.": "The proxy address has no host.",
    "Некорректный порт прокси.": "Invalid proxy port.",
    "В адресе прокси не указан порт (например host:8080).": "The proxy address has no port (for example host:8080).",
    "Порт прокси должен быть в диапазоне 1–65535.": "The proxy port must be in the range 1–65535.",
    "Проверяю…": "Checking…",
    "Подключаюсь к Twitch…": "Connecting to Twitch…",
    "Редактировать канал": "Edit channel",
    "логин канала или ссылка twitch.tv/…": "channel login or twitch.tv/… link",
    "необязательно": "optional",
    "Заметка": "Note",
    "обычный": "normal",
    " из 5": " of 5",
    "Чем выше приоритет, тем раньше канал займёт слот просмотра, когда живых каналов больше, чем слотов, и тем позже будет вытеснен другим каналом.": "The higher the priority, the sooner the channel takes a watch slot when there are more live channels than slots, and the later it is replaced by another channel.",
    "Приоритет": "Priority",
    "Канал активен": "Channel enabled",
    "Активные действия канала": "Channel actions",
    "Прокси используется для всех каналов этого аккаунта: HTTP, HTTPS или SOCKS5.": "The proxy is used for all channels of this account: HTTP, HTTPS or SOCKS5.",
    "Итоговое действие: канал → аккаунт → общие настройки. «Как в общих» использует значение из вкладки «Действия».": "Effective action: channel → account → global settings. \"Global default\" uses the value from the Actions tab.",
    "Каналы можно добавить позже в главном окне.": "You can add channels later in the main window.",
    "Режим «Вход через Twitch (код)»:\n• баланс, статусы, просмотр и пассивные баллы за просмотр;\n• бонусы, прогнозы, рейды и дропсы — Twitch их не блокирует.": "Mode \"Sign in via Twitch (code)\":\n• balance, statuses, watching and passive watch points;\n• bonuses, predictions, raids and drops — Twitch does not block them.",
    "Режим «Токен из браузера»:\n• баланс, статусы, просмотр и пассивные баллы за просмотр;\n• НЕ работают бонусы, прогнозы, рейды и дропсы — Twitch отклоняет их (integrity-check).\nЧтобы работало всё, нажмите «Войти через Twitch (код)».": "Mode \"Browser token\":\n• balance, statuses, watching and passive watch points;\n• bonuses, predictions, raids and drops DO NOT work — Twitch rejects them (integrity check).\nTo make everything work, click \"Sign in via Twitch (code)\".",
    "Вход через Twitch отменён.": "Twitch sign-in cancelled.",
    "Вход выполнен. Нажмите «Сохранить».": "Signed in. Press \"Save\".",
    "Вставьте OAuth-токен.": "Paste an OAuth token.",
    "Укажите OAuth-токен.": "Enter an OAuth token.",
    "Приоритет 1–5 помогает, когда живых каналов больше, чем слотов просмотра: сначала занимаются слоты каналов с высоким приоритетом. Если живых каналов не больше, чем слотов, смотрятся все. «Обычный» — очередь по кругу.\nДействия можно переопределить для канала: итог берётся из канала, затем аккаунта, затем общих настроек.": "Priority 1–5 matters when there are more live channels than watch slots: high-priority channels take slots first. If there are no more live channels than slots, all of them are watched. \"Normal\" means round-robin.\nActions can be overridden per channel: the result comes from the channel, then the account, then global settings.",
    # --- статистика ---------------------------------------------------------
    "Текущая сессия": "Current session",
    "24 часа": "24 hours",
    "7 дней": "7 days",
    "30 дней": "30 days",
    "Статистика канала": "Channel statistics",
    "Период": "Period",
    "ПОЛУЧЕНО БАЛЛОВ": "POINTS EARNED",
    "за текущую сессию": "this session",
    "сундуков собрано": "chests claimed",
    "участий": "participations",
    "0 побед · 0 поражений": "0 wins · 0 losses",
    "ЗА ЧТО НАЧИСЛЕНЫ БАЛЛЫ": "POINTS BREAKDOWN",
    "за последние 30 дней": "last 30 days",
    "за последнюю сессию": "last session",
    "за последние 24 часа": "last 24 hours",
    "за последние 7 дней": "last 7 days",
    "За выбранный период начислений не было": "No points earned in the selected period",
    "Баллы учитываются по событиям Twitch, которые видит майнер. Twitch не отдаёт историю начислений через API, поэтому, пока приложение закрыто, события не записываются. Опросы не поддерживаются — они не начисляют баллы.": "Points are tracked from Twitch events the miner sees. Twitch does not expose point history via API, so events are not recorded while the app is closed. Polls are not supported — they do not award points.",
    "нет данных о сессии": "no session data",
    # --- массовое добавление ------------------------------------------------
    "Добавить каналы списком": "Add channels in bulk",
    "Вставьте логины или ссылки — по одному в строке. Дубликаты будут пропущены.": "Paste logins or links — one per line. Duplicates will be skipped.",
    "fps_shaka\nxqc\nhttps://www.twitch.tv/example\n\nМожно через запятую или пробел.": "fps_shaka\nxqc\nhttps://www.twitch.tv/example\n\nYou can separate with commas or spaces.",
    "Действия для добавляемых каналов": "Actions for added channels",
    "Добавить": "Add",
    "Проверьте данные": "Check your input",
    "Вставьте хотя бы один канал.": "Enter at least one channel.",
    "Некоторые каналы пропущены": "Some channels were skipped",
    # --- настройки ----------------------------------------------------------
    "Общие правила действий, интервалы и сеть. Переопределения задаются в аккаунте и канале.": "Global action rules, intervals and network. Overrides are set per account and channel.",
    "Действия": "Actions",
    "Общие": "General",
    "Сеть": "Network",
    "Журнал": "Log",
    "О программе": "About",
    "Автоматически забирать бонусные сундуки на каналах.": "Automatically claim bonus chests on channels.",
    "Симулировать просмотр: video-play и minute-watched для пассивных баллов.": "Simulate watching: video-play and minute-watched for passive points.",
    "Делать ставки в прогнозах каналов незадолго до закрытия окна.": "Bet on channel predictions shortly before they close.",
    "Присоединяться к рейдам стримера. За рейд обычно начисляют +250 баллов.": "Join streamer raids. A raid usually awards +250 points.",
    "Смотреть каналы с активными кампаниями Twitch Drops и забирать награды.": "Watch channels with active Twitch Drops campaigns and claim rewards.",
    " мин": " min",
    " с": " s",
    " баллов": " points",
    "не менять": "don't rotate",
    "Смена канала в слоте": "Rotate channel in slot",
    "Сколько каналов смотреть одновременно с одного аккаунта. Рекомендуется 2 — одновременно Twitch больше не засчитывает.": "How many channels to watch simultaneously per account. 2 is recommended — Twitch does not count more at once.",
    "Одновременных просмотров": "Simultaneous watches",
    "Сворачивать в трей при закрытии": "Minimize to tray on close",
    "Запускать свёрнутым в трей": "Start minimized to tray",
    "Автоматически запускать майнер при старте приложения": "Start the miner automatically when the app starts",
    "Показывать уведомление при получении бонуса": "Show a notification when a bonus is claimed",
    "Показывать аватарки аккаунтов и каналов": "Show account and channel avatars",
    "Загружать аватарки профилей Twitch: у аккаунтов в боковой панели и у каналов слева от ника и логина.": "Load Twitch profile avatars: for accounts in the sidebar and for channels left of the name and login.",
    "Следить за упоминаниями в чате (@ваш_логин)": "Watch chat mentions (@your_login)",
    "Отдельное анонимное подключение к чату: покажет, кто, где и когда вас упомянул.": "A separate anonymous chat connection: shows who mentioned you, where and when.",
    "Опрос live-каналов": "Live channel polling",
    "Опрос офлайн-каналов": "Offline channel polling",
    "Проверка статусов": "Status polling",
    "Первая пауза": "Initial pause",
    "Максимальная пауза": "Max pause",
    "Device id после неудач": "Rotate device id after failures",
    "Не чаще, чем раз в": "No more than once every",
    "Стратегия": "Strategy",
    "Доля баланса": "Balance share",
    "Максимум за ставку": "Max bet",
    "Сбросить": "Reset",
    "авто — с главной страницы twitch.tv": "auto — from the twitch.tv home page",
    "Тем PubSub на соединение": "PubSub topics per connection",
    "Язык телеметрии": "Telemetry language",
    "Уровень журнала": "Log level",
    "Строк в окне журнала": "Log lines in the window",
    "Открыть папку логов": "Open logs folder",
    "Открыть папку данных": "Open data folder",
    "Русский": "Russian",
    "Умная — за большинством": "Smart — follow the majority",
    "Первый исход (синий)": "First outcome (blue)",
    "Второй исход (розовый)": "Second outcome (pink)",
    "Наибольший коэффициент": "Highest odds",
    "Смена канала в слоте освобождает место другому live-каналу с тем же приоритетом. 0 — не менять до конца эфира.\nОдновременных просмотров: рекомендуется ставить 2 канала, так как одновременно Twitch больше не засчитывает.": "Rotating a channel in a slot frees the place for another live channel with the same priority. 0 — don't rotate until the stream ends.\nSimultaneous watches: 2 channels are recommended, because Twitch does not count more at once.",
    "Повторные попытки при ошибке": "Retries on error",
    "Вместо общей паузы на 10 минут пауза действует только на канал и растёт экспоненциально. После нескольких неудач приложение само создаст новую веб-сессию (device id) и обновит Client-Version.": "Instead of a global 10-minute pause, the pause applies only to the channel and grows exponentially. After several failures the app creates a new web session (device id) and updates Client-Version.",
    "Автоучастие включается на вкладке «Действия». Здесь настраиваются стратегия, доля баланса и лимит ставки.": "Auto-participation is enabled on the Actions tab. Strategy, balance share and bet limit are configured here.",
    "Ставка не делается, если на канале меньше 10 баллов. Опросы каналов не начисляют баллы, поэтому в автоучастие не входят.": "No bet is placed if the channel has fewer than 10 points. Channel polls do not award points, so they are not part of auto-participation.",
    "Прокси задаётся в аккаунте и используется для всех его каналов. Поддерживаются HTTP, HTTPS и SOCKS5. Изменение Client-Version обычно не требуется.": "The proxy is set per account and used for all its channels. HTTP, HTTPS and SOCKS5 are supported. Changing Client-Version is usually not required.",
    "Проверьте настройки": "Check settings",
    "Максимальная пауза не может быть меньше первой паузы.": "Max pause cannot be less than the initial pause.",
    "Это общие правила для всех аккаунтов и каналов. В аккаунте и канале каждое действие можно переопределить: включить или выключить.": "These are global rules for all accounts and channels. Each action can be overridden per account and channel: on or off.",
    "Бонусы, прогнозы, рейды и дропсы — активные действия. Для них нужен вход «Войти через Twitch (код)». В режиме токена из браузера работают просмотр и пассивные баллы за просмотр.": "Bonuses, predictions, raids and drops are active actions. They require \"Sign in via Twitch (code)\". With a browser token, watching and passive watch points work.",
    "Мультиаккаунтный майнер канальных баллов Twitch с современным интерфейсом: бонусы, прогнозы, рейды, Twitch Drops, симуляция просмотра, прокси для каждого аккаунта и трёхуровневые настройки действий.": "Multi-account Twitch channel points miner with a modern interface: bonuses, predictions, raids, Twitch Drops, watch simulation, per-account proxy and three-level action settings.",
    "Twitch не документирует внутренние API. Автоматизация просмотра и начисления баллов может нарушать условия использования Twitch — используйте на свой страх и риск, лучше на аккаунте, который не жалко потерять. OAuth-токен даёт полный доступ к аккаунту: не передавайте его третьим лицам.": "Twitch does not document its internal APIs. Automating watching and point collection may violate Twitch's Terms of Service — use at your own risk, preferably on an account you can afford to lose. An OAuth token grants full access to the account: never share it with third parties.",
    # --- прочее -------------------------------------------------------------
    "Twitch не вернул токен.": "Twitch did not return a token.",
    "Код не получен": "Code not received",
    "Ожидаю подтверждения": "Waiting for confirmation",
    "Код готов и скопирован в буфер обмена. Ожидаю подтверждения на twitch.tv/activate…": "The code is ready and copied to the clipboard. Waiting for confirmation at twitch.tv/activate…",
    "Работает всё: бонусы, прогнозы, просмотр и баланс. Код вводится один раз на twitch.tv/activate": "Everything works: bonuses, predictions, watching and balance. The code is entered once at twitch.tv/activate",
    "Не удалось распознать:": "Could not recognize:",
    "Ошибка обработки события интерфейса: %r": "UI event handling error: %r",
}


_PATTERNS: list[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]]] = [
    # Количество каналов/упоминаний и прочие числительные.
    (re.compile(r"^(\d+) канал$"), r"\1 channel"),
    (re.compile(r"^(\d+) канала$"), r"\1 channels"),
    (re.compile(r"^(\d+) каналов$"), r"\1 channels"),
    (re.compile(r"^(\d+) упоминание$"), r"\1 mention"),
    (re.compile(r"^(\d+) упоминания$"), r"\1 mentions"),
    (re.compile(r"^(\d+) упоминаний$"), r"\1 mentions"),
    (re.compile(r"^(\d+) сессий$"), r"\1 sessions"),
    (re.compile(r"^([\d\s]+) с баллами$"), r"\1 with points"),
    (re.compile(r"^([\d\s]+) очков$"), r"\1 points"),
    (re.compile(r"^([\d\s]+) баллов за рейды$"), r"\1 raid points"),
    (re.compile(r"^([\d\s]+) мин$"), r"\1 min"),
    (re.compile(r"^(\d+) мин (\d+) с$"), r"\1 min \2 s"),
    (re.compile(r"^(\d+) ч (\d+) мин$"), r"\1 h \2 min"),
    (re.compile(r"^(\d+) с$"), r"\1 s"),
    (re.compile(r"^(\d+) баллов$"), r"\1 points"),
    (re.compile(r"^(\d+) побед · (\d+) поражений$"), _wins_losses),
    (re.compile(r"^ставок: (\d+)$"), r"bets: \1"),
    # Таблица каналов.
    (re.compile(r"^В эфире · (.+)$"), r"Live · \1"),
    (re.compile(r"^Статус: (в эфире|офлайн)$"), _status_dot),
    (re.compile(r"^Приоритет: обычный$"), "Priority: normal"),
    (re.compile(r"^Приоритет: (\d+) из 5 — смотрим в первую очередь$"), r"Priority: \1 of 5 — watched first"),
    (re.compile(r"^Приоритет: (\d+)$"), r"Priority: \1"),
    (re.compile(r"^Категория: (.+)$"), r"Category: \1"),
    (re.compile(r"^Зрителей: (.+)$"), r"Viewers: \1"),
    (re.compile(r"^Баланс: (.+)$"), r"Balance: \1"),
    (re.compile(r"^Бонус: доступен, повтор через (\d+) с$"), r"Bonus: available, retry in \1 s"),
    (re.compile(r"^Бонус: доступен$"), "Bonus: available"),
    (re.compile(r"^Неудачных попыток бонуса подряд: (\d+)$"), r"Failed bonus attempts in a row: \1"),
    (re.compile(r"^Просмотр: (\d+) мин$"), r"Watch: \1 min"),
    (re.compile(r"^Ошибка бонуса: (.*)$"), r"Bonus error: \1"),
    (re.compile(r"^Последняя ошибка: (.*)$"), r"Last error: \1"),
    (re.compile(r"^Отслеживается: (да|нет)$"), lambda m: f"Followed: {'yes' if m.group(1) == 'да' else 'no'}"),
    (re.compile(r"^Подписан: (да|нет)$"), lambda m: f"Subscribed: {'yes' if m.group(1) == 'да' else 'no'}"),
    (re.compile(r"^Действия: (.+)$"), lambda m: "Actions: " + _translate_action_list(m.group(1))),
    (re.compile(r"^(\d+) ★ \((\d+) из 5\)$"), _priority_label),
    # Статусы и действия в боковой панели/окнах.
    (re.compile(r"^(.+) · (как в общих|как у аккаунта)$"), _action_editor_state),
    (re.compile(r"^(включено|выключено) · (как в общих|как у аккаунта)$"), _action_editor_state),
    (re.compile(r"^Наследовать настройку более высокого уровня \(сейчас: (включено|выключено)\)$"), lambda m: f"Inherit the higher-level setting (now: {'enabled' if m.group(1) == 'включено' else 'disabled'})"),
    (re.compile(r"^Сейчас смотрю: (.+)$"), r"Now watching: \1"),
    (re.compile(r"^([^\n]+)\n(вход через Twitch \(код\)|токен из браузера)\nканалов: (\d+)(?:\nсейчас смотрю: (.+))?$", re.S), _sidebar_tooltip),
    (re.compile(r"^([^ \n]+)  ·  (\d+) (канал|канала|каналов)  ·  (вход по коду|токен из браузера)$"), _account_tooltip),
    (re.compile(r"^(\d+) (канал|канала|каналов)  ·  (вход по коду|токен из браузера)$"), _account_tooltip_no_login),
    # Главное окно: аккаунты, каналы, приоритеты.
    (re.compile(r'^Аккаунт «(.+)» добавлен$'), r'Account "\1" added'),
    (re.compile(r'^Аккаунт «(.+)» сохранён$'), r'Account "\1" saved'),
    (re.compile(r'^Удалён аккаунт «(.+)»$'), r'Account "\1" deleted'),
    (re.compile(r'^Канал @(.+) добавлен$'), r"Channel @\1 added"),
    (re.compile(r'^Канал @(.+) сохранён$'), r"Channel @\1 saved"),
    (re.compile(r'^Канал @(.+) удалён$'), r"Channel @\1 deleted"),
    (re.compile(r"^Добавлено каналов: (\d+)$"), r"Channels added: \1"),
    (re.compile(r'^В аккаунт «(.+)» добавлено каналов: (\d+)$'), r'Added \2 channels to account "\1"'),
    (re.compile(r'^Проверяю токен «(.+)»…$'), r'Checking token for "\1"…'),
    (re.compile(r"^Проверяю бонус на @(.+)…$"), r"Checking bonus on @\1…"),
    (re.compile(r"^Обновляю @(.+)…$"), r"Refreshing @\1…"),
    (re.compile(r"^Приоритет (.+) — каналов: (\d+)$"), _priority_status),
    (re.compile(r"^(.+): (включено|выключено) для каналов: (.+)$"), _action_status),
    (re.compile(r"^Действия каналов сброшены к настройкам аккаунта: (.+)$"), r"Channel actions reset to account defaults: \1"),
    (re.compile(r'^Действия аккаунта «(.+)» снова как в общих настройках$'), r'Account "\1" actions reset to global defaults'),
    (re.compile(r'^Удалить аккаунт «(.+)» и (\d+) (канал|канала|каналов)\?\n\nOAuth-токен и настройки каналов будут удалены\.$'), _account_confirm),
    (re.compile(r'^Удалить канал @(.+) из аккаунта «(.+)»\?$'), r'Delete channel @\1 from account "\2"?'),
    (re.compile(r"^Настройки сохранены и (.+)$"), _settings_level),
    (re.compile(r"^В работе: (.+)$"), lambda m: "Running: " + _translate(m.group(1))),
    (re.compile(r"^Бонус получен: (.+)$"), lambda m: "Bonus claimed: " + _translate(m.group(1))),
    (re.compile(r"^\+(\d+) очков на (.+), баланс (\d+)$"), _bonus_message),
    (re.compile(r"^\+(\d+) очков на (.+)$"), _bonus_message),
    (re.compile(r"^Упоминание от @(.+) в #(.+): (.*)$"), _mention_message),
    (re.compile(r"^Упоминание в чате · #(.+)$"), r"Chat mention · #\1"),
    (re.compile(r"^Упоминания · (\d+)$"), r"Mentions · \1"),
    (re.compile(r"^ЖУРНАЛ · (.+)$"), r"LOG · \1"),
    (re.compile(r"^(.+)\nПрокси аккаунта: (.+)$", re.S), lambda m: f"{_translate(m.group(1))}\nAccount proxy: {m.group(2)}"),
    (re.compile(r"^Аккаунт: <b>(.+)</b> \(@(.+)\)\.<br>(.+)<br><br>Можно запускать майнер\.$", re.S), _account_html),
    (re.compile(r"^(.+)\n\nСкопируйте свежий cookie auth-token с twitch.tv и обновите аккаунт\.$", re.S), _auth_error),
    # Диалоги.
    (re.compile(r"^Не удалось войти: (.+)$", re.S), r"Sign-in failed: \1"),
    (re.compile(r"^Не удалось: (.+)$", re.S), r"Failed: \1"),
    (re.compile(r"^Вход выполнен: (.+) \(@(.+)\)\. Нажмите «Сохранить»\.$"), _signed_in),
    (re.compile(r"^Токен рабочий: (.+) \(@(.+)\)\. Работают баланс, статусы, просмотр и пассивные баллы за просмотр\. Бонусы, прогнозы, рейды и дропсы — не работают: для них нажмите «Войти через Twitch \(код\)»\.$"), _token_ok_limited),
    (re.compile(r"^Токен рабочий: (.+) \(@(.+)\)\. Работает всё: баланс, просмотр, бонусы, прогнозы, рейды и дропсы\.$"), _token_ok_full),
    (re.compile(r"^Канал @(.+) уже добавлен в этот аккаунт\.$"), r"Channel @\1 is already added to this account."),
    (re.compile(r"^(.+) · начислений: (\d+)$"), _stats_period),
    (re.compile(r"^(\d+) баллов$"), _prediction_bet),
    (re.compile(r"^Конфигурация: (.+)$"), r"Configuration: \1"),
    (re.compile(r"^Не удалось распознать:\n([\s\S]*)$"), _unrecognized),
    (re.compile(r"^Некорректный логин канала: (.+)\. Ожидается логин Twitch \(латиница, цифры, подчёркивание, 2–25 символов\)\.$"), r"Invalid channel login: \1. Expected a Twitch login (Latin letters, digits, underscore, 2–25 characters)."),
    (re.compile(r"^Неподдерживаемая схема прокси: (.+)\. Используйте http, https, socks4 или socks5\.$"), r"Unsupported proxy scheme: \1. Use http, https, socks4 or socks5."),
    (re.compile(r"^Конфигурация (.+) повреждена: ожидался JSON-объект\.$"), r"Configuration \1 is corrupted: expected a JSON object."),
    (re.compile(r"^Не удалось сохранить конфигурацию (.+): (.+)$"), r"Could not save configuration \1: \2"),
    (re.compile(r"^(.+)\n\nБудет создана новая конфигурация\.$", re.S), _error_config),
]


# --- перевод строк журнала ------------------------------------------------

_LOG_FRAGMENTS: dict[str, str] = {
    "без прокси": "no proxy",
    "аккаунт": "account",
    "без названия": "untitled",
    "дропсы": "drops",
    "токен отклонён — просмотр остановлен": "token rejected — watching stopped",
    "канал отключён": "channel disabled",
    "офлайн — сессия завершена": "offline — session ended",
    "стрим перезапущен — нужна новая сессия": "stream restarted — a new session is needed",
    "дроп получен — перезапуск просмотра для следующей награды": (
        "drop claimed — restarting watch for the next reward"
    ),
}

_NETWORK_LABELS_EN: dict[str, str] = {
    "сеть недоступна": "network unavailable",
    "соединение потеряно": "connection lost",
    "соединение прервано": "connection interrupted",
    "соединение сброшено": "connection reset",
    "таймаут подключения": "connection timed out",
    "подключение отклонено": "connection refused",
    "хост недоступен": "host unreachable",
    "не удалось найти сервер": "could not resolve server",
    "сервер разорвал соединение": "server closed the connection",
    "не удалось подключиться": "could not connect",
    "сетевая ошибка": "network error",
}

_LOG_ACTION_NAMES: dict[str, str] = {
    "бонусы": "bonuses",
    "просмотр": "watch",
    "прогнозы": "predictions",
    "рейды": "raids",
    "дропсы": "drops",
}

_LOG_PREDICTION_OUTCOMES: dict[str, str] = {
    "WIN": "win",
    "LOSE": "loss",
    "LOSS": "loss",
    "REFUND": "refund",
    "CANCEL": "cancelled",
    "CANCELED": "cancelled",
}

_LOG_EN: dict[str, str] = {
    "Подключаюсь к Twitch…": "Connecting to Twitch…",
    "Режим «Токен из браузера»: работают баланс, статусы, просмотр и пассивные баллы за просмотр. Бонусы, прогнозы, рейды и дропсы Twitch отклоняет (integrity-check). Чтобы работало всё — откройте аккаунт и нажмите «Войти через Twitch (код)».": (
        '"Browser token" mode: balance, statuses, watching and passive watch points work. '
        "Twitch rejects bonuses, predictions, raids and drops (integrity check). "
        'To make everything work, open the account and click "Sign in via Twitch (code)".'
    ),
    "PubSub пропущен: клиент не создан": "PubSub skipped: client not created",
    "PubSub отклонил OAuth-токен (ERR_BADAUTH). События claim-available недоступны; бонусы продолжат проверяться периодическим опросом.": (
        "PubSub rejected the OAuth token (ERR_BADAUTH). claim-available events are "
        "unavailable; bonuses will continue to be checked by periodic polling."
    ),
    "[WATCH] Нет live-каналов для симуляции просмотра; жду stream-up…": (
        "[WATCH] No live channels to simulate watching; waiting for stream-up…"
    ),
    "[BONUS] Нет каналов с включённым действием «Бонусы»": (
        '[BONUS] No channels have the "Bonuses" action enabled'
    ),
    "Запуск майнера": "Starting the miner",
    "Остановка майнера по команде пользователя": "Stopping the miner on user request",
    "Настройки сохранены; изменения применятся после перезапуска": (
        "Settings saved; changes will apply after restarting the miner"
    ),
    "Настройки сохранены": "Settings saved",
    "Приложение завершено": "Application closed",
}


def _log_fragment(value: str) -> str:
    return _LOG_FRAGMENTS.get(value, value)


def _log_network_label(value: str) -> str:
    return _NETWORK_LABELS_EN.get(value, value)


def _log_error_fragment(value: str) -> str:
    prefix = "потеряно соединение с Twitch ("
    if value.startswith(prefix) and value.endswith(")"):
        label = value[len(prefix) : -1]
        return f"connection to Twitch lost ({_log_network_label(label)})"
    return value


def _log_balance_suffix(value: str) -> str:
    return value.replace(", баланс ", ", balance ")


def _log_base_suffix(value: str) -> str:
    return value.replace(" (базово +", " (base +").replace(" очков)", " points)")


def _log_bonus_tail(value: str) -> str:
    return value.replace(", множители: ", ", multipliers: ").replace(
        ", баланс ", ", balance "
    )


def _log_drop_suffix(value: str) -> str:
    if not value:
        return ""
    inner = value.strip()
    if inner.startswith("(") and inner.endswith(")"):
        inner = inner[1:-1]
    inner = re.sub(
        r"кампания «([^»]*)»",
        lambda match: f'campaign "{match.group(1)}"',
        inner,
    )
    return " (" + inner + ")"


def _log_action_summary(value: str) -> str:
    parts: list[str] = []
    for part in value.split(", "):
        name, separator, rest = part.partition(" ")
        parts.append(f"{_LOG_ACTION_NAMES.get(name, name)}{separator}{rest}")
    return ", ".join(parts)


def _log_prediction_outcome(value: str) -> str:
    return _LOG_PREDICTION_OUTCOMES.get(value.upper(), value)


_LOG_PATTERNS: list[
    tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]]
] = [
    # --- движок: запуск, остановка, сеть ---------------------------------
    (
        re.compile(r"^Фоновая задача (.+) завершилась с ошибкой: (.*)$"),
        lambda m: f"Background task {m.group(1)} failed: {_log_error_fragment(m.group(2))}",
    ),
    (
        re.compile(r"^Ошибка авторизации: (.*)$"),
        lambda m: f"Authorization error: {_log_error_fragment(m.group(1))}",
    ),
    (
        re.compile(
            r"^\[ОШИБКА\] Потеряно соединение с Twitch \((.+)\)\. Переподключение через (\d+) с…$"
        ),
        lambda m: (
            f"[ERROR] Lost connection to Twitch ({_log_network_label(m.group(1))}). "
            f"Reconnecting in {m.group(2)} s…"
        ),
    ),
    (
        re.compile(r"^\[ОШИБКА\] Потеряно соединение с Twitch \((.+)\)\.$"),
        lambda m: (
            f"[ERROR] Lost connection to Twitch ({_log_network_label(m.group(1))})."
        ),
    ),
    (
        re.compile(r"^Не удалось запустить аккаунт: (.*)$"),
        lambda m: f"Could not start the account: {_log_error_fragment(m.group(1))}",
    ),
    (
        re.compile(r"^Аккаунт: (.+) \(@(.+), id (.+)\)$"),
        r"Account: \1 (@\2, id \3)",
    ),
    (
        re.compile(
            r"^Готово: каналов (\d+), в эфире (\d+)\. Прокси: (.*?)\. Действия: (.*)\. "
            r"Опрос=([\d.]+) с, пауза при ошибке=([\d.]+)–([\d.]+) с\.$"
        ),
        lambda m: (
            f"Ready: channels {m.group(1)}, live {m.group(2)}. "
            f"Proxy: {_log_fragment(m.group(3))}. "
            f"Actions: {_log_action_summary(m.group(4))}. "
            f"Poll={m.group(5)} s, error pause={m.group(6)}–{m.group(7)} s."
        ),
    ),
    (
        re.compile(
            r"^Остановлено\. Бонусов: (\d+) на (\d+) очков; рейдов: (\d+) \(\+(\d+) очков\); "
            r"замечено по PubSub: \+(\d+); watch-минут: (\d+)\.$"
        ),
        (
            r"Stopped. Bonuses: \1 for \2 points; raids: \3 (+\4 points); "
            r"observed via PubSub: +\5; watch minutes: \6."
        ),
    ),
    (
        re.compile(r"^Не удалось обновить статусы \((.+)\): (.*)$"),
        lambda m: (
            f"Could not refresh statuses ({_log_fragment(m.group(1))}): "
            f"{_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(r"^Канал (.+) не найден в Twitch — проверьте логин$"),
        r"Channel \1 was not found on Twitch — check the login",
    ),
    (
        re.compile(r"^\[LIVE\] (.+?) \((.+)\): (.*), зрителей: (.+)$"),
        r"[LIVE] \1 (\2): \3, viewers: \4",
    ),
    (
        re.compile(r"^\[OFFLINE\] (.+) \((.+)\) завершил трансляцию$"),
        r"[OFFLINE] \1 (\2) ended the stream",
    ),
    (
        re.compile(r"^\[LIVE\] (.+) \((.+)\) перезапустил трансляцию$"),
        r"[LIVE] \1 (\2) restarted the stream",
    ),
    (
        re.compile(r"^Не удалось получить список отслеживаемых каналов: (.*)$"),
        lambda m: f"Could not fetch followed channels: {_log_error_fragment(m.group(1))}",
    ),
    (
        re.compile(r"^Не удалось проверить Twitch Drops для (.+?): (.*)$"),
        lambda m: (
            f"Could not check Twitch Drops for {m.group(1)}: "
            f"{_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(r"^\[DROPS\] (.+): на канале доступны Twitch Drops$"),
        r"[DROPS] \1: Twitch Drops are available on the channel",
    ),
    (
        re.compile(r"^Не удалось обновить инвентарь дропсов: (.*)$"),
        lambda m: f"Could not refresh the drops inventory: {_log_error_fragment(m.group(1))}",
    ),
    (
        re.compile(r"^\[DROPS\] Не удалось получить дроп: токен не принят Twitch \((.+)\)$"),
        r"[DROPS] Could not claim the drop: token rejected by Twitch (\1)",
    ),
    (
        re.compile(r"^\[DROPS\] Не удалось получить дроп (.+?): (.*)$"),
        lambda m: (
            f"[DROPS] Could not claim drop {m.group(1)}: "
            f"{_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(r"^Ошибка получения дропа (.+?): (.*)$"),
        lambda m: f"Drop claim error {m.group(1)}: {_log_error_fragment(m.group(2))}",
    ),
    (
        re.compile(r"^\[DROPS\] Twitch не выдал дроп (.+) \(статус (.+)\)$"),
        r"[DROPS] Twitch did not grant drop \1 (status \2)",
    ),
    (
        re.compile(r"^\[DROPS\] (.+?): получен дроп «([^»]+)»(.*)$"),
        lambda m: (
            f"[DROPS] {_log_fragment(m.group(1))}: drop \"{m.group(2)}\" claimed"
            f"{_log_drop_suffix(m.group(3))}"
        ),
    ),
    (
        re.compile(r"^\[DROPS\] (@\S+): прогресс (\d+)/(\d+) мин$"),
        r"[DROPS] \1: progress \2/\3 min",
    ),
    # --- движок: баланс, бонусы, баллы ------------------------------------
    (
        re.compile(r"^Ошибка опроса (.+?): (.*)$"),
        lambda m: f"Polling error {m.group(1)}: {_log_error_fragment(m.group(2))}",
    ),
    (
        re.compile(r"^(.+): Twitch ограничил запросы \(429\); пауза канала 60 с$"),
        r"\1: Twitch rate-limited requests (429); channel paused for 60 s",
    ),
    (
        re.compile(r"^Не удалось получить стартовый баланс (.+?): (.*)$"),
        lambda m: (
            f"Could not fetch the starting balance for {m.group(1)}: "
            f"{_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(r"^Не удалось получить баланс/бонус (.+?): (.*)$"),
        lambda m: (
            f"Could not fetch balance/bonus for {m.group(1)}: "
            f"{_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(
            r"^\[POINTS\] (.+?): канальные баллы недоступны "
            r"\(не партнёр/нет программы или нет доступа\)$"
        ),
        r"[POINTS] \1: channel points are unavailable (not a partner / no points program or no access)",
    ),
    (
        re.compile(r"^\[POINTS\] (.+?): стартовый баланс (\d+)$"),
        r"[POINTS] \1: starting balance \2",
    ),
    (
        re.compile(r"^\[POINTS\] Баланс (.+?): (\d+) → (\d+) \(\+(\d+)\)$"),
        r"[POINTS] Balance \1: \2 → \3 (+\4)",
    ),
    (
        re.compile(r"^\[POINTS\] Баланс (.+?): (\d+) → (\d+) \(([+-]?\d+)\)$"),
        r"[POINTS] Balance \1: \2 → \3 (\4)",
    ),
    (
        re.compile(r"^\[BONUS\] На канале (.+?) доступен бонусный сундук(.*)$"),
        lambda m: (
            f"[BONUS] A bonus chest is available on channel {m.group(1)}"
            f"{_log_base_suffix(m.group(2))}"
        ),
    ),
    (
        re.compile(r"^\[BONUS\] (.+?): доступных бонусных сундуков сейчас нет$"),
        r"[BONUS] \1: no bonus chests available right now",
    ),
    (
        re.compile(
            r"^\[BONUS\] (.+?): Twitch не пропустил бонус \(integrity-check\)\. "
            r"Пауза только этого канала: повтор через ~(\d+) с\. Остальные каналы работают\. "
            r"Если аккаунт в режиме «Токен из браузера» — бонусы, прогнозы, рейды и дропсы "
            r"не работают: откройте аккаунт и нажмите «Войти через Twitch \(код\)»\. "
            r"Причина: (.*)$"
        ),
        lambda m: (
            f"[BONUS] {m.group(1)}: Twitch rejected the bonus (integrity check). "
            f"Only this channel is paused: retrying in ~{m.group(2)} s. "
            "Other channels keep working. If the account uses \"Browser token\" mode, "
            "bonuses, predictions, raids and drops do not work: open the account and click "
            "\"Sign in via Twitch (code)\". "
            f"Reason: {_log_error_fragment(m.group(3))}"
        ),
    ),
    (
        re.compile(
            r"^\[BONUS\] (.+?): integrity-check снова не пройден \(попытка (\d+)\), "
            r"следующая через ~(\d+) с$"
        ),
        r"[BONUS] \1: integrity check failed again (attempt \2), next try in ~\3 s",
    ),
    (
        re.compile(r"^\[BONUS\] (.+?): Twitch ограничил запросы; повтор через ~(\d+) с$"),
        r"[BONUS] \1: Twitch rate-limited requests; retrying in ~\2 s",
    ),
    (
        re.compile(
            r"^\[BONUS\] (.+?): не удалось получить бонус (.+?): (.*)\. Повтор через ~(\d+) с$"
        ),
        lambda m: (
            f"[BONUS] {m.group(1)}: could not claim bonus {m.group(2)}: "
            f"{_log_error_fragment(m.group(3))}. Retrying in ~{m.group(4)} s"
        ),
    ),
    (
        re.compile(
            r"^\[BONUS\] (.+?): бонус (.+?) уже недоступен \(код (.+?)\) — помечаю обработанным$"
        ),
        r"[BONUS] \1: bonus \2 is no longer available (code \3) — marking as handled",
    ),
    (
        re.compile(
            r"^\[BONUS\] (.+?): не удалось получить бонус (.+?) — код (.+?); "
            r"повтор через ~(\d+) с$"
        ),
        r"[BONUS] \1: could not claim bonus \2 — code \3; retrying in ~\4 s",
    ),
    (
        re.compile(r"^\[BONUS\] (.+?): получен бонус \+(\d+) очков \(база: (.*)\)(.*)$"),
        lambda m: (
            f"[BONUS] {m.group(1)}: bonus claimed +{m.group(2)} points "
            f"(base: {_log_bonus_tail(m.group(3))})"
            f"{_log_balance_suffix(m.group(4))}"
        ),
    ),
    (
        re.compile(
            r"^\[BONUS\] (.+?): (\d+) неудач подряд — создаю новую веб-сессию \(device id\) "
            r"и обновляю Client-Version, чтобы пройти integrity-check\. "
            r"Повторные попытки продолжаются\.$"
        ),
        (
            r"[BONUS] \1: \2 failures in a row — creating a new web session (device id) "
            r"and updating Client-Version to pass the integrity check. Retries continue."
        ),
    ),
    (
        re.compile(r"^\[BONUS\] Ручная проверка сундуков: каналов — (\d+)$"),
        r"[BONUS] Manual chest check: channels — \1",
    ),
    (
        re.compile(r"^Токен аккаунта не принимается Twitch: (.*)$"),
        lambda m: (
            f"Twitch does not accept the account token: {_log_error_fragment(m.group(1))}"
        ),
    ),
    (
        re.compile(r"^PubSub не запущен \((.*)\): (.*)$"),
        lambda m: (
            f"PubSub not started ({_log_fragment(m.group(1))}): "
            f"{_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(r"^PubSub claim-claimed: канал (.+), claim (.+)$"),
        r"PubSub claim-claimed: channel \1, claim \2",
    ),
    (
        re.compile(r"^\[CHAT\] @(\S+) упомянул\(а\) вас в #(\S+): (.*)$"),
        r"[CHAT] @\1 mentioned you in #\2: \3",
    ),
    (
        re.compile(r"^\[POINTS\] \+(\d+) очков на (.+?): награда за watch streak(.*)$"),
        lambda m: (
            f"[POINTS] +{m.group(1)} points on {m.group(2)}: watch streak reward"
            f"{_log_balance_suffix(m.group(3))}"
        ),
    ),
    (
        re.compile(r"^\[RAID\] \+(\d+) очков на (.+?) за участие в рейде(.*)$"),
        lambda m: (
            f"[RAID] +{m.group(1)} points on {m.group(2)} for joining the raid"
            f"{_log_balance_suffix(m.group(3))}"
        ),
    ),
    (
        re.compile(r"^\[POINTS\] \+(\d+) очков на (.+?) \(([^()]*)\)(.*)$"),
        lambda m: (
            f"[POINTS] +{m.group(1)} points on {m.group(2)} ({m.group(3)})"
            f"{_log_balance_suffix(m.group(4))}"
        ),
    ),
    (
        re.compile(r"^\[POINTS\] \+(\d+) очков для неизвестного канала (.+?) \(([^()]*)\)$"),
        r"[POINTS] +\1 points for unknown channel \2 (\3)",
    ),
    # --- движок: рейды ----------------------------------------------------
    (
        re.compile(r"^\[RAID\] (.+?): рейд (.+?) → (.+), присоединяюсь…$"),
        r"[RAID] \1: raid \2 → \3, joining…",
    ),
    (
        re.compile(
            r"^\[RAID\] (.+?): рейд отклонён \(integrity-check\)\. "
            r"В режиме «Токен из браузера» рейды не работают — откройте аккаунт и нажмите "
            r"«Войти через Twitch \(код\)»\. Причина: (.*)$"
        ),
        lambda m: (
            f"[RAID] {m.group(1)}: raid rejected (integrity check). "
            "In \"Browser token\" mode raids do not work — open the account and click "
            "\"Sign in via Twitch (code)\". "
            f"Reason: {_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(r"^\[RAID\] (.+?): рейд отклонён \(integrity-check\): (.*)$"),
        lambda m: (
            f"[RAID] {m.group(1)}: raid rejected (integrity check): "
            f"{_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(r"^\[RAID\] (.+?): рейд снова отклонён: (.*)$"),
        lambda m: (
            f"[RAID] {m.group(1)}: raid rejected again: "
            f"{_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(r"^\[RAID\] (.+?): не удалось присоединиться к рейду: (.*)$"),
        lambda m: (
            f"[RAID] {m.group(1)}: could not join the raid: "
            f"{_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(
            r"^\[RAID\] (.+?): участвую в рейде на (.+) "
            r"\(\+250 баллов начислятся на канале назначения\)$"
        ),
        r"[RAID] \1: joining the raid on \2 (+250 points will be credited to the target channel)",
    ),
    (
        re.compile(r"^\[RAID\] (.+?): Twitch отклонил рейд \((.+)\)$"),
        r"[RAID] \1: Twitch rejected the raid (\2)",
    ),
    # --- движок: прогнозы -------------------------------------------------
    (
        re.compile(r"^\[PREDICT\] (.+?): прогноз «(.*)», до закрытия ([\d.]+) с$"),
        lambda m: (
            f"[PREDICT] {m.group(1)}: prediction \"{_log_fragment(m.group(2))}\", "
            f"{m.group(3)} s until close"
        ),
    ),
    (
        re.compile(r"^\[PREDICT\] (.+?): прогноз уже закрыт, ставка пропущена$"),
        r"[PREDICT] \1: prediction is already closed, bet skipped",
    ),
    (
        re.compile(r"^\[PREDICT\] (.+?): для ставки нужно минимум 10 баллов \(сейчас (\d+)\)$"),
        r"[PREDICT] \1: at least 10 points are required to bet (now \2)",
    ),
    (
        re.compile(
            r"^\[PREDICT\] (.+?): ставка отклонена integrity-check\. "
            r"В режиме «Токен из браузера» прогнозы не работают — нажмите "
            r"«Войти через Twitch \(код\)»\. Причина: (.*)$"
        ),
        lambda m: (
            f"[PREDICT] {m.group(1)}: bet rejected (integrity check). "
            "In \"Browser token\" mode predictions do not work — click "
            "\"Sign in via Twitch (code)\". "
            f"Reason: {_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(r"^\[PREDICT\] (.+?): ставка отклонена integrity-check: (.*)$"),
        lambda m: (
            f"[PREDICT] {m.group(1)}: bet rejected (integrity check): "
            f"{_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(r"^\[PREDICT\] (.+?): не удалось сделать ставку: (.*)$"),
        lambda m: (
            f"[PREDICT] {m.group(1)}: could not place the bet: "
            f"{_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(
            r"^\[PREDICT\] (.+?): ставка (\d+) баллов на «(.*)» в прогнозе «(.*)»$"
        ),
        lambda m: (
            f"[PREDICT] {m.group(1)}: bet {m.group(2)} points on \"{m.group(3)}\" "
            f"in prediction \"{m.group(4)}\""
        ),
    ),
    (
        re.compile(r"^\[PREDICT\] (.+?): Twitch отклонил ставку \((.+)\)$"),
        r"[PREDICT] \1: Twitch rejected the bet (\2)",
    ),
    (
        re.compile(r"^\[PREDICT\] Прогноз «(.*)»: победа, \+(\d+) баллов$"),
        lambda m: f'[PREDICT] Prediction "{m.group(1)}": win, +{m.group(2)} points',
    ),
    (
        re.compile(r"^\[PREDICT\] Прогноз «(.*)»: ([^,]+), ([+-]\d+) баллов$"),
        lambda m: (
            f"[PREDICT] Prediction \"{m.group(1)}\": "
            f"{_log_prediction_outcome(m.group(2))}, {m.group(3)} points"
        ),
    ),
    (
        re.compile(r"^Не удалось проверить stream-up для (.+?): (.*)$"),
        lambda m: (
            f"Could not check stream-up for {m.group(1)}: "
            f"{_log_error_fragment(m.group(2))}"
        ),
    ),
    # --- движок: просмотр -------------------------------------------------
    (
        re.compile(
            r"^\[WATCH\] (.+?): (токен отклонён — просмотр остановлен|канал отключён|"
            r"офлайн — сессия завершена|стрим перезапущен — нужна новая сессия|"
            r"дроп получен — перезапуск просмотра для следующей награды)$"
        ),
        lambda m: f"[WATCH] {m.group(1)}: {_log_fragment(m.group(2))}",
    ),
    (
        re.compile(r"^\[WATCH\] Ротация: (.+?) → (.+) \(P(\d+)\)$"),
        r"[WATCH] Rotation: \1 → \2 (P\3)",
    ),
    (
        re.compile(r"^\[WATCH\] PlaybackAccessToken для (.+?) не получен: (.*)$"),
        lambda m: (
            f"[WATCH] PlaybackAccessToken not received for {m.group(1)}: "
            f"{_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(r"^\[WATCH\] Токен просмотра (.+?) пуст — возможно, эфир уже закончился$"),
        r"[WATCH] Playback token for \1 is empty — the stream may have ended",
    ),
    (
        re.compile(r"^\[WATCH\] Не удалось отправить video-play для (.+?): (.*)$"),
        lambda m: (
            f"[WATCH] Could not send video-play for {m.group(1)}: "
            f"{_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(
            r"^\[WATCH\] Смотрю (.+?) \((.+)\), stream (\S+); "
            r"первое начисление через ~([\d.]+) с$"
        ),
        r"[WATCH] Watching \1 (\2), stream \3; first credit in ~\4 s",
    ),
    (
        re.compile(
            r"^\[WATCH\] Одновременных просмотров: (\d+) "
            r"\(приоритеты 0–5 действуют только при конкуренции за слоты\)$"
        ),
        r"[WATCH] Simultaneous watches: \1 (priorities 0–5 apply only when live channels compete for slots)",
    ),
    (
        re.compile(
            r"^\[WATCH\] Приоритет: (.+?) \(P(\d+)(.*?)\) вытесняет (.+?) \(P(\d+)(.*?)\)$"
        ),
        lambda m: (
            f"[WATCH] Priority: {m.group(1)} (P{m.group(2)}{m.group(3).replace(', дропсы', ', drops')}) "
            f"replaces {m.group(4)} (P{m.group(5)}{m.group(6).replace(', дропсы', ', drops')})"
        ),
    ),
    (
        re.compile(r"^\[WATCH\] Слот (\d+)/(\d+): (.+?) \(P(\d+)\)$"),
        r"[WATCH] Slot \1/\2: \3 (P\4)",
    ),
    (
        re.compile(r"^\[WATCH\] minute-watched #(\d+) для (.+)$"),
        r"[WATCH] minute-watched #\1 for \2",
    ),
    (
        re.compile(r"^\[WATCH\] Не удалось отправить minute-watched для (.+?): (.*)$"),
        lambda m: (
            f"[WATCH] Could not send minute-watched for {m.group(1)}: "
            f"{_log_error_fragment(m.group(2))}"
        ),
    ),
    # --- движок: прочее ---------------------------------------------------
    (
        re.compile(r"^Движок аварийно остановлен: (.*)$"),
        lambda m: f"Engine stopped unexpectedly: {_log_error_fragment(m.group(1))}",
    ),
    (
        re.compile(r"^Запуск: аккаунтов (\d+), каналов (\d+)$"),
        r"Starting: accounts \1, channels \2",
    ),
    (
        re.compile(r"^Движок остановлен за ([\d.]+) с\.$"),
        r"Engine stopped in \1 s.",
    ),
    (
        re.compile(r"^Команда (.+) не выполнена: (.*)$"),
        lambda m: f"Command {m.group(1)} failed: {_log_error_fragment(m.group(2))}",
    ),
    # --- чат, конфиг, история, PubSub, состояние --------------------------
    (
        re.compile(
            r"^\[CHAT\] Читаю чат для @(\S+): каналов (\d+)\. "
            r"Упоминания появятся в «Упоминаниях»\.$"
        ),
        r'[CHAT] Reading chat for @\1: \2 channels. Mentions will appear in "Mentions".',
    ),
    (
        re.compile(r"^Чат-IRC: соединение потеряно \((.*)\); повтор через ([\d.]+) с$"),
        lambda m: (
            f"Chat IRC: connection lost ({_log_error_fragment(m.group(1))}); "
            f"retrying in {m.group(2)} s"
        ),
    ),
    (
        re.compile(r"^Не удалось разобрать аккаунт из конфига: (.*)$"),
        r"Could not parse account from config: \1",
    ),
    (
        re.compile(r"^Некорректный прокси аккаунта в конфиге: (.*)$"),
        r"Invalid account proxy in config: \1",
    ),
    (
        re.compile(r"^Пропускаю некорректный канал в конфиге: (.*)$"),
        r"Skipping invalid channel in config: \1",
    ),
    (
        re.compile(r"^Не удалось прочитать историю (.+?): (.*)$"),
        lambda m: f"Could not read history {m.group(1)}: {_log_error_fragment(m.group(2))}",
    ),
    (
        re.compile(r"^Не удалось очистить историю (.+?): (.*)$"),
        lambda m: f"Could not clear history {m.group(1)}: {_log_error_fragment(m.group(2))}",
    ),
    (
        re.compile(r"^Не удалось записать историю (.+?): (.*)$"),
        lambda m: f"Could not write history {m.group(1)}: {_log_error_fragment(m.group(2))}",
    ),
    (
        re.compile(r"^HTTP-сессия через SOCKS-прокси (.+)$"),
        r"HTTP session via SOCKS proxy \1",
    ),
    (
        re.compile(r"^PubSub #(\d+): неизвестный тип сообщения (.+)$"),
        r"PubSub #\1: unknown message type \2",
    ),
    (
        re.compile(r"^Ошибка асинхронного обработчика PubSub: (.*)$"),
        lambda m: f"PubSub async handler error: {_log_error_fragment(m.group(1))}",
    ),
    (
        re.compile(r"^PubSub #(\d+)/(\d+): сервер просит переподключиться$"),
        r"PubSub #\1/\2: server requested reconnect",
    ),
    (
        re.compile(r"^PubSub #(\d+)/(\d+): переподключение установлено \((\d+) тем\)$"),
        r"PubSub #\1/\2: reconnected (\3 topics)",
    ),
    (
        re.compile(r"^PubSub #(\d+)/(\d+): подключён \((\d+) тем\)$"),
        r"PubSub #\1/\2: connected (\3 topics)",
    ),
    (
        re.compile(r"^PubSub #(\d+): не-JSON кадр: (.*)$"),
        r"PubSub #\1: non-JSON frame: \2",
    ),
    (
        re.compile(r"^PubSub #(\d+)/(\d+): ошибка подписки \[(.+?)\]: (.*)$"),
        lambda m: (
            f"PubSub #{m.group(1)}/{m.group(2)}: subscription error "
            f"[{m.group(3)}]: {_log_error_fragment(m.group(4))}"
        ),
    ),
    (
        re.compile(r"^PubSub #(\d+)/(\d+): подписка \[(.+?)\] подтверждена$"),
        r"PubSub #\1/\2: subscription [\3] confirmed",
    ),
    (
        re.compile(
            r"^PubSub #(\d+)/(\d+): соединение потеряно \((.*)\); "
            r"переподключение через ~([\d.]+) с$"
        ),
        lambda m: (
            f"PubSub #{m.group(1)}/{m.group(2)}: connection lost "
            f"({_log_error_fragment(m.group(3))}); reconnecting in ~{m.group(4)} s"
        ),
    ),
    (
        re.compile(r"^PubSub #(\d+): не-JSON message в теме (.+)$"),
        r"PubSub #\1: non-JSON message in topic \2",
    ),
    (
        re.compile(r"^Ошибка обработчика PubSub для темы (.+)$"),
        r"PubSub handler error for topic \1",
    ),
    (
        re.compile(r"^PubSub #(\d+)/(\d+): не получен PONG за ([\d.]+) с — переподключаюсь$"),
        r"PubSub #\1/\2: no PONG received within \3 s — reconnecting",
    ),
    (
        re.compile(r"^Не удалось сохранить состояние сессии (.+?): (.*)$"),
        lambda m: (
            f"Could not save session state {m.group(1)}: {_log_error_fragment(m.group(2))}"
        ),
    ),
    (
        re.compile(r"^Не удалось прочитать (.+?) \((.*)\) — создаю новое состояние сессии$"),
        lambda m: (
            f"Could not read {m.group(1)} ({_log_error_fragment(m.group(2))}) — "
            "creating a new session state"
        ),
    ),
    (
        re.compile(r"^TV device flow: нет связи с Twitch \((.*)\); пробую снова$"),
        lambda m: (
            f"TV device flow: no connection to Twitch ({_log_error_fragment(m.group(1))}); "
            "retrying"
        ),
    ),
    # --- GUI --------------------------------------------------------------
    (
        re.compile(r"^T-Miner ([\w.+-]+) запущен\. Данные: (.*)$"),
        r"T-Miner \1 started. Data: \2",
    ),
    (
        re.compile(r"^Ошибка конфигурации: (.*)$"),
        r"Configuration error: \1",
    ),
    (
        re.compile(r"^Добавлен аккаунт «(.+)» \((\d+) каналов\)$"),
        r'Account "\1" added (\2 channels)',
    ),
    (
        re.compile(r"^Удалён аккаунт «(.+)»$"),
        r'Account "\1" deleted',
    ),
    (
        re.compile(r"^В аккаунт «(.+)» добавлено каналов: (\d+)$"),
        r'Added \2 channels to account "\1"',
    ),
    (
        re.compile(r"^Не удалось сохранить конфигурацию: (.*)$"),
        r"Could not save the configuration: \1",
    ),
    (
        re.compile(r"^Ошибка обработки события интерфейса: ([\s\S]*)$"),
        r"UI event handling error: \1",
    ),
]


def _translate_log_line(message: str) -> str:
    exact = _LOG_EN.get(message)
    if exact is not None:
        return exact
    for pattern, replacement in _LOG_PATTERNS:
        match = pattern.match(message)
        if match is None:
            continue
        if callable(replacement):
            return replacement(match)
        return match.expand(replacement)
    return _translate(message)


def _translate_widget(widget: QWidget) -> None:
    if widget is None:
        return
    try:
        if _no_translate(widget):
            return
    except RuntimeError:
        return

    # Текст метки/кнопки.
    if isinstance(widget, QLabel):
        try:
            text = widget.text()
        except RuntimeError:
            return
        if text:
            source = str(widget.property(_SOURCE_TEXT) or text)
            widget.setProperty(_SOURCE_TEXT, source)
            _orig_label_set_text(widget, tr(source))
    elif isinstance(widget, QAbstractButton):
        try:
            text = widget.text()
        except RuntimeError:
            return
        if text:
            source = str(widget.property(_SOURCE_TEXT) or text)
            widget.setProperty(_SOURCE_TEXT, source)
            _orig_button_set_text(widget, tr(source))

    # Подсказка.
    try:
        tooltip = widget.toolTip()
        if tooltip:
            source = str(widget.property(_SOURCE_TOOLTIP) or tooltip)
            widget.setProperty(_SOURCE_TOOLTIP, source)
            _orig_set_tooltip(widget, tr(source))
    except RuntimeError:
        pass

    # Заголовок окна.
    try:
        title = widget.windowTitle()
        if title:
            source = str(widget.property(_SOURCE_TITLE) or title)
            widget.setProperty(_SOURCE_TITLE, source)
            _orig_set_window_title(widget, tr(source))
    except RuntimeError:
        pass

    # Плейсхолдер.
    if isinstance(widget, QLineEdit):
        try:
            placeholder = widget.placeholderText()
            if placeholder:
                source = str(widget.property(_SOURCE_PLACEHOLDER) or placeholder)
                widget.setProperty(_SOURCE_PLACEHOLDER, source)
                _orig_set_placeholder(widget, tr(source))
        except RuntimeError:
            pass

    # Суффикс/специальный текст спинбокса.
    if isinstance(widget, QAbstractSpinBox):
        try:
            suffix = widget.suffix()  # type: ignore[attr-defined]
            if suffix:
                source = str(widget.property(_SOURCE_SUFFIX) or suffix)
                widget.setProperty(_SOURCE_SUFFIX, source)
                _set_suffix(widget, tr(source))
        except (AttributeError, RuntimeError):
            pass
        try:
            special = widget.specialValueText()
            if special:
                source = str(widget.property(_SOURCE_SPECIAL) or special)
                widget.setProperty(_SOURCE_SPECIAL, source)
                _orig_set_special(widget, tr(source))
        except (AttributeError, RuntimeError):
            pass

    # Пункты выпадающих списков.
    if isinstance(widget, QComboBox):
        try:
            _retranslate_combo(widget)
        except RuntimeError:
            pass

    # Вкладки.
    if isinstance(widget, QTabWidget):
        try:
            _retranslate_tabs(widget)
        except RuntimeError:
            pass

    # Заголовки таблиц.
    if isinstance(widget, QTableWidget):
        try:
            _retranslate_headers(widget)
        except RuntimeError:
            pass

    # Заголовок группы.
    if isinstance(widget, QGroupBox):
        try:
            title = widget.title()
            if title:
                source = str(widget.property(_SOURCE_TITLE) or title)
                widget.setProperty(_SOURCE_TITLE, source)
                _orig_set_group_title(widget, tr(source))
        except RuntimeError:
            pass

    # Меню и действия.
    if isinstance(widget, QMenu):
        try:
            _retranslate_menu(widget)
        except RuntimeError:
            pass


def _retranslate_combo(combo: QComboBox) -> None:
    for index in range(combo.count()):
        source = combo.itemData(index, _ITEM_SOURCE)
        if not source:
            source = combo.itemText(index)
            combo.setItemData(index, source, _ITEM_SOURCE)
        _orig_set_item_text(combo, index, tr(str(source)))


def _retranslate_tabs(tabs: QTabWidget) -> None:
    for index in range(tabs.count()):
        page = tabs.widget(index)
        source = ""
        if page is not None:
            source = str(page.property(_SOURCE_TEXT) or "")
        if not source:
            source = tabs.tabText(index)
            if page is not None:
                page.setProperty(_SOURCE_TEXT, source)
        _orig_set_tab_text(tabs, index, tr(source))


def _retranslate_headers(table: QTableWidget) -> None:
    source = table.property(_SOURCE_HEADERS)
    if not source:
        source = [
            table.horizontalHeaderItem(index).text()
            if table.horizontalHeaderItem(index) is not None
            else ""
            for index in range(table.columnCount())
        ]
        table.setProperty(_SOURCE_HEADERS, source)
    _orig_set_headers(table, [tr(str(item)) for item in source])


def _retranslate_menu(menu: QMenu) -> None:
    title = menu.title()
    if title:
        source = str(menu.property(_SOURCE_MENU) or title)
        menu.setProperty(_SOURCE_MENU, source)
        _orig_menu_set_title(menu, tr(source))
    for action in menu.actions():
        text = action.text()
        if text:
            source = str(action.property(_ACTION_SOURCE) or text)
            action.setProperty(_ACTION_SOURCE, source)
            _orig_action_set_text(action, tr(source))
        tooltip = action.toolTip()
        if tooltip:
            source = str(action.property(_SOURCE_TOOLTIP) or tooltip)
            action.setProperty(_SOURCE_TOOLTIP, source)
            _orig_action_set_tooltip(action, tr(source))


def retranslate_all() -> None:
    app = QApplication.instance()
    if app is None:
        return
    for widget in app.allWidgets():
        try:
            _translate_widget(widget)
        except RuntimeError:
            continue


def retranslate_menu(menu: QMenu) -> None:
    _retranslate_menu(menu)


# --- установка перехватчиков ------------------------------------------------

_orig_label_set_text = QLabel.setText
_orig_button_set_text = QAbstractButton.setText
_orig_set_tooltip = QWidget.setToolTip
_orig_set_window_title = QWidget.setWindowTitle
_orig_set_placeholder = QLineEdit.setPlaceholderText
_orig_set_special = QAbstractSpinBox.setSpecialValueText
_orig_spin_set_suffix = QSpinBox.setSuffix
_orig_dspin_set_suffix = QDoubleSpinBox.setSuffix
_orig_set_group_title = QGroupBox.setTitle
_orig_set_item_text = QComboBox.setItemText
_orig_set_tab_text = QTabWidget.setTabText
_orig_set_headers = QTableWidget.setHorizontalHeaderLabels
_orig_menu_set_title = QMenu.setTitle
_orig_action_set_text = QAction.setText
_orig_action_set_tooltip = QAction.setToolTip
_orig_combo_add_item = QComboBox.addItem
_orig_combo_insert_item = QComboBox.insertItem
_orig_combo_set_item_text = QComboBox.setItemText
_orig_tabs_add_tab = QTabWidget.addTab
_orig_tabs_insert_tab = QTabWidget.insertTab
_orig_tabs_set_tab_text = QTabWidget.setTabText
_orig_table_set_headers = QTableWidget.setHorizontalHeaderLabels
_orig_menu_add_action = QMenu.addAction
_orig_menu_add_menu = QMenu.addMenu
_orig_item_set_tooltip = QListWidgetItem.setToolTip
_orig_spin_set_special = QAbstractSpinBox.setSpecialValueText


def _set_suffix(widget: QAbstractSpinBox, text: str) -> None:
    if isinstance(widget, QDoubleSpinBox):
        _orig_dspin_set_suffix(widget, text)
    elif isinstance(widget, QSpinBox):
        _orig_spin_set_suffix(widget, text)


class _LanguageFilter(QObject):
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.Show, QEvent.Type.Polish):
            if isinstance(obj, QWidget):
                try:
                    _translate_widget(obj)
                    if obj.isWindow() or isinstance(obj, (QMenu, QComboBox, QTabWidget)):
                        for child in obj.findChildren(QWidget):
                            _translate_widget(child)
                except RuntimeError:
                    pass
        return False


def install(app: QApplication) -> None:
    """Ставит перехватчики текста. Безопасно вызывать несколько раз."""
    global _installed
    if _installed:
        return
    _installed = True

    def label_set_text(self: QLabel, text: str) -> None:
        if _no_translate(self):
            _orig_label_set_text(self, text)
            return
        self.setProperty(_SOURCE_TEXT, text)
        _orig_label_set_text(self, tr(text))

    def button_set_text(self: QAbstractButton, text: str) -> None:
        if _no_translate(self):
            _orig_button_set_text(self, text)
            return
        self.setProperty(_SOURCE_TEXT, text)
        _orig_button_set_text(self, tr(text))

    def set_tooltip(self: QWidget, text: str) -> None:
        if _no_translate(self):
            _orig_set_tooltip(self, text)
            return
        self.setProperty(_SOURCE_TOOLTIP, text)
        _orig_set_tooltip(self, tr(text))

    def set_window_title(self: QWidget, title: str) -> None:
        self.setProperty(_SOURCE_TITLE, title)
        _orig_set_window_title(self, tr(title))

    def set_placeholder(self: QLineEdit, text: str) -> None:
        self.setProperty(_SOURCE_PLACEHOLDER, text)
        _orig_set_placeholder(self, tr(text))

    def spin_set_suffix(self: QAbstractSpinBox, text: str) -> None:
        self.setProperty(_SOURCE_SUFFIX, text)
        _set_suffix(self, tr(text))

    def spin_set_special(self: QAbstractSpinBox, text: str) -> None:
        self.setProperty(_SOURCE_SPECIAL, text)
        _orig_set_special(self, tr(text))

    def group_set_title(self: QGroupBox, title: str) -> None:
        self.setProperty(_SOURCE_TITLE, title)
        _orig_set_group_title(self, tr(title))

    def combo_add_item(self: QComboBox, text: Any, user_data: Any = None) -> None:
        source = str(text)
        _orig_combo_add_item(self, tr(source), user_data)
        self.setItemData(self.count() - 1, source, _ITEM_SOURCE)

    def combo_insert_item(self: QComboBox, index: int, text: Any, user_data: Any = None) -> None:
        source = str(text)
        _orig_combo_insert_item(self, index, tr(source), user_data)
        self.setItemData(index, source, _ITEM_SOURCE)

    def combo_set_item_text(self: QComboBox, index: int, text: Any) -> None:
        source = str(text)
        self.setItemData(index, source, _ITEM_SOURCE)
        _orig_combo_set_item_text(self, index, tr(source))

    def tabs_add_tab(self: QTabWidget, page: QWidget, text: str) -> int:
        source = str(text)
        page.setProperty(_SOURCE_TEXT, source)
        return _orig_tabs_add_tab(self, page, tr(source))

    def tabs_insert_tab(self: QTabWidget, index: int, page: QWidget, text: str) -> int:
        source = str(text)
        page.setProperty(_SOURCE_TEXT, source)
        return _orig_tabs_insert_tab(self, index, page, tr(source))

    def tabs_set_tab_text(self: QTabWidget, index: int, text: str) -> None:
        page = self.widget(index)
        source = str(text)
        if page is not None:
            page.setProperty(_SOURCE_TEXT, source)
        _orig_tabs_set_tab_text(self, index, tr(source))

    def table_set_headers(self: QTableWidget, labels: list[str]) -> None:
        sources = [str(label) for label in labels]
        self.setProperty(_SOURCE_HEADERS, sources)
        _orig_table_set_headers(self, [tr(label) for label in sources])

    def menu_add_action(self: QMenu, *args: Any, **kwargs: Any) -> QAction:
        args_list = list(args)
        index = None
        if args_list and isinstance(args_list[0], str):
            index = 0
        elif len(args_list) >= 2 and isinstance(args_list[1], str):
            index = 1
        source = str(args_list[index]) if index is not None else ""
        if index is not None:
            args_list[index] = tr(source)
        action = _orig_menu_add_action(self, *args_list, **kwargs)
        if source:
            action.setProperty(_ACTION_SOURCE, source)
        return action

    def menu_add_menu(self: QMenu, *args: Any, **kwargs: Any) -> QMenu:
        args_list = list(args)
        index = None
        if args_list and isinstance(args_list[0], str):
            index = 0
        elif len(args_list) >= 2 and isinstance(args_list[1], str):
            index = 1
        source = str(args_list[index]) if index is not None else ""
        if index is not None:
            args_list[index] = tr(source)
        menu = _orig_menu_add_menu(self, *args_list, **kwargs)
        if source:
            menu.setProperty(_SOURCE_MENU, source)
        return menu

    def item_set_tooltip(self: QListWidgetItem, text: str) -> None:
        self.setData(_ITEM_SOURCE, text)
        _orig_item_set_tooltip(self, tr(text))

    QLabel.setText = label_set_text  # type: ignore[method-assign]
    QAbstractButton.setText = button_set_text  # type: ignore[method-assign]
    QWidget.setToolTip = set_tooltip  # type: ignore[method-assign]
    QWidget.setWindowTitle = set_window_title  # type: ignore[method-assign]
    QLineEdit.setPlaceholderText = set_placeholder  # type: ignore[method-assign]
    QSpinBox.setSuffix = spin_set_suffix  # type: ignore[method-assign]
    QDoubleSpinBox.setSuffix = spin_set_suffix  # type: ignore[method-assign]
    QAbstractSpinBox.setSpecialValueText = spin_set_special  # type: ignore[method-assign]
    QGroupBox.setTitle = group_set_title  # type: ignore[method-assign]
    QComboBox.addItem = combo_add_item  # type: ignore[method-assign]
    QComboBox.insertItem = combo_insert_item  # type: ignore[method-assign]
    QComboBox.setItemText = combo_set_item_text  # type: ignore[method-assign]
    QTabWidget.addTab = tabs_add_tab  # type: ignore[method-assign]
    QTabWidget.insertTab = tabs_insert_tab  # type: ignore[method-assign]
    QTabWidget.setTabText = tabs_set_tab_text  # type: ignore[method-assign]
    QTableWidget.setHorizontalHeaderLabels = table_set_headers  # type: ignore[method-assign]
    QMenu.addAction = menu_add_action  # type: ignore[method-assign]
    QMenu.addMenu = menu_add_menu  # type: ignore[method-assign]
    QListWidgetItem.setToolTip = item_set_tooltip  # type: ignore[method-assign]

    filter_object = _LanguageFilter(app)
    app.installEventFilter(filter_object)
    app._tms_language_filter = filter_object  # type: ignore[attr-defined]


__all__ = [
    "current_language",
    "install",
    "on_language_changed",
    "retranslate_all",
    "retranslate_menu",
    "set_language",
    "tr",
    "tr_log",
]
