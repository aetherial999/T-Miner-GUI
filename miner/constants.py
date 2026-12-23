"""Константы Twitch и значения по умолчанию."""

from __future__ import annotations

# Публичный Client-Id веб-клиента Twitch (тот же, что использует сайт twitch.tv).
DEFAULT_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"
# Client-Id TV-клиента. Мутации (бонусы, прогнозы) с ним не требуют
# Client-Integrity — так работает референсный майнер rdavydov.
TV_CLIENT_ID = "ue6666qo983tsx6so1t0vnawi233wa"

# Значение на случай, если не удастся получить свежий buildID с twitch.tv.
# Актуальный buildID берётся из window.__twilightBuildID на главной странице.
FALLBACK_CLIENT_VERSION = "f707005d-c228-4548-ac0e-583b829122fa"

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

GQL_URL = "https://gql.twitch.tv/gql"
INTEGRITY_URL = "https://gql.twitch.tv/integrity"
TWITCH_HOME_URL = "https://www.twitch.tv/"
PUBSUB_URL = "wss://pubsub-edge.twitch.tv/v1"

CLIENT_VERSION_TTL_SECONDS = 3600.0
INTEGRITY_REFRESH_FRACTION = 0.9

# Версия ядра плеера из веб-клиента Twitch (косметическое поле телеметрии).
PLAYER_CORE_VERSION = "1.60.0-rc.1"

# Сколько раз подряд пытаться пройти integrity-check, прежде чем включить паузу.
INTEGRITY_ATTEMPTS = 3
