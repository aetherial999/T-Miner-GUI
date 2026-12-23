"""Сборка и кодирование Spade-событий просмотра (video-play / minute-watched).

Веб-клиент Twitch отправляет телеметрию просмотра в GraphQL-мутацию SendEvents
в виде gzip+base64 от JSON-массива событий.
"""

from __future__ import annotations

import base64
import gzip
import json
import random
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from .constants import BROWSER_UA, PLAYER_CORE_VERSION


def iso_utc(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(time.time() if ts is None else ts, tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def encode_spade_events(events: Sequence[Mapping[str, Any]]) -> str:
    """JSON -> gzip (level=1) -> base64 (формат GZIP_B64 для SendEvents)."""
    raw = json.dumps(list(events), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    compressed = gzip.compress(raw, compresslevel=1, mtime=0)
    return base64.b64encode(compressed).decode("ascii")


@dataclass
class SpadeContext:
    """Данные аккаунта, канала и сессии, необходимые для телеметрии."""

    user_id: str
    user_login: str
    channel_login: str
    channel_id: str
    broadcast_id: str
    device_id: str
    app_session_id: str
    page_session_id: str
    tab_session_id: str
    benchmark_session_id: str
    benchmark_server_id: str
    localstorage_device_id: str
    client_version: str
    game_id: str | None = None
    game_name: str | None = None
    broadcaster_software: str | None = None
    language: str = "en"
    received_language: str = "en-US"
    is_partner: bool = False


class WatchSession:
    """Одна «сессия просмотра» одного канала.

    ``video_play_event()`` отправляется при начале просмотра, затем
    ``minute_watched_event(1)``, ``(2)``, ... примерно раз в минуту.
    """

    def __init__(self, ctx: SpadeContext, first_offset_seconds: float = 30.0) -> None:
        self.ctx = ctx
        self.first_offset_seconds = float(first_offset_seconds)
        self.play_session_id = secrets.token_hex(16)
        self.video_session_id = str(random.randint(10**15, 10**17))
        self.serving_id = secrets.token_hex(16)
        self.started_at = time.time()
        try:
            self._user_id_int = int(ctx.user_id)
        except (TypeError, ValueError):
            self._user_id_int = 0

    def elapsed(self) -> float:
        return max(0.0, time.time() - self.started_at)

    def _base_properties(self, now: float) -> dict[str, Any]:
        ctx = self.ctx
        props: dict[str, Any] = {
            "app_fullscreen": False,
            "app_session_id": ctx.app_session_id,
            "app_version": ctx.client_version,
            "aspect_ratio": 1.7777777777777777,
            "audio_codec": "mp4a.40.2",
            "autoplayed": True,
            "backend": "mediaplayer",
            "backend_version": PLAYER_CORE_VERSION,
            "batch_time": int(now),
            "benchmark_server_id": ctx.benchmark_server_id,
            "benchmark_session_id": ctx.benchmark_session_id,
            "bornuser": False,
            "broadcast_id": ctx.broadcast_id,
            "broadcaster_software": ctx.broadcaster_software or "unknown_rtmp",
            "browser": BROWSER_UA.removeprefix("Mozilla/"),
            "browser_family": "chrome",
            "browser_version": "131.0",
            "channel": ctx.channel_login,
            "channel_id": ctx.channel_id,
            "chat_visibility_status": "visible",
            "chat_visible": True,
            "client_app": "twilight",
            "client_build_id": ctx.client_version,
            "client_time": iso_utc(now),
            "collapse_left": True,
            "collapse_right": False,
            "consent_comscore_ok": True,
            "content_classification_label_set": "[]",
            "content_mode": "live",
            "core_version": PLAYER_CORE_VERSION,
            "device_id": ctx.device_id,
            "device_manufacturer": "",
            "device_model": "",
            "distinct_id": ctx.device_id,
            "domain": "www.twitch.tv",
            "hidden": False,
            "host": "www.twitch.tv",
            "host_channel": None,
            "host_channel_id": None,
            "initial_buffer_duration": 1000,
            "is_ad_playing": False,
            "is_dvr": False,
            "is_following": False,
            "is_live": True,
            "is_pbyp": False,
            "is_skyline_player": False,
            "language": ctx.language,
            "live": True,
            "localstorage_device_id": ctx.localstorage_device_id,
            "location": "channel",
            "logged_in": True,
            "login": ctx.user_login,
            "low_latency": True,
            "mobile_connection_type": "unknown",
            "mse_support": True,
            "muted": False,
            "os_name": "windows",
            "os_version": "10.0",
            "page_session_id": ctx.page_session_id,
            "partner": ctx.is_partner,
            "platform": "web",
            "play_session_id": self.play_session_id,
            "playback_gated": False,
            "playback_route": "LEGACY",
            "player": "site",
            "player_size_mode": "default",
            "preferred_language": ctx.language,
            "protocol": "HLS",
            "quality": "auto",
            "received_language": ctx.received_language,
            "referrer": "",
            "referrer_domain": "",
            "referrer_host": "",
            "referrer_url": "",
            "requested_playback_route": "LEGACY",
            "serving_id": self.serving_id,
            "session_device_id": ctx.device_id,
            "squad_stream_id": None,
            "squad_stream_presentation_id": None,
            "squad_stream_session_id": None,
            "staff": False,
            "stream_type": "live",
            "subscriber": None,
            "tab_session_id": ctx.tab_session_id,
            "theme": "dark",
            "time": now,
            "transcode_mode": "cbr_v1",
            "turbo": False,
            "url": f"https://www.twitch.tv/{ctx.channel_login}",
            "user_agent": BROWSER_UA,
            "user_id": self._user_id_int,
            "viewer_exemption_reason": None,
            "viewport_height": 700,
            "viewport_width": 1000,
            "volume": 0.5,
        }
        if ctx.game_id:
            props["game_id"] = ctx.game_id
            props["category_id"] = ctx.game_id
        if ctx.game_name:
            props["game"] = ctx.game_name
        return props

    def video_play_event(self) -> dict[str, Any]:
        now = time.time()
        props = self._base_properties(now)
        props.update(
            {
                "autoplay_succeeded": True,
                "client_time_millis": int(now * 1000),
                "current_bitrate": 3_400_000,
                "current_fps": 60,
                "in_ad": False,
                "is_first_video_play": True,
                "manifest_cluster": "cloudfront_prod",
                "manifest_node": "weaver",
                "manifest_node_type": "weaver_cluster",
                "media_container": "MP2T",
                "minutes_logged": 0,
                "playback_renditions": "{}",
                "preloaded": False,
                "sink_type": "mse",
                "stream_format": "720p60",
                "time_for_token_load": 70,
                "time_since_load_start": 1500,
                "time_spent_hidden": 0,
                "time_to_master_playlist_ready": 90,
                "time_to_master_playlist_request": 15,
                "time_to_play_attempt": 1000,
                "time_to_play_intent": 15,
                "time_to_segment_ready": 900,
                "time_to_segment_request": 800,
                "time_to_variant_ready": 300,
                "time_to_variant_request": 100,
                "transcoder_version": "",
                "vid_height": 720,
                "vid_width": 1280,
                "video_buffer_size": 2.0,
                "video_codec": "avc1.4D4020",
                "video_decoder_name": "MediaSource",
                "video_session_id": self.video_session_id,
            }
        )
        return {"event": "video-play", "properties": props}

    def minute_watched_event(self, minutes_logged: int) -> dict[str, Any]:
        now = time.time()
        elapsed = self.elapsed()
        props = self._base_properties(now)
        props.update(
            {
                "average_bitrate": 3_400_000,
                "battery_percent": 1,
                "buffered_position": round(elapsed + self.first_offset_seconds + 10.0, 3),
                "content_classification_label_set": "[]",
                "current_bitrate": 3_400_000,
                "current_fps": 60.0,
                "decoded_frames": int(max(1.0, elapsed) * 60),
                "dropped_frames": 0,
                "estimated_bandwidth": 1_300_000_000,
                "gap_skip_count": 0,
                "gap_skip_duration": 0,
                "gpu_supported": False,
                "hls_latency_broadcaster": 2900,
                "hls_latency_encoder": 2700,
                "hls_latency_ingest": 3000,
                "is_mod": False,
                "minutes_logged": int(minutes_logged),
                "playback_rate": 1,
                "player_position": round(elapsed + self.first_offset_seconds, 3),
                "player_state": "Playing",
                "rendered_frames": int(max(1.0, elapsed) * 60),
                "seconds_offset": round(self.first_offset_seconds, 6),
                "sink_buffer_size": 2.3,
                "sink_type": "mse",
                "stream_format": "720p60",
                "stream_format_changes": "{}",
                "thermal_state": None,
                "time_spent_hidden": 0,
                "transport_discontinuities": 0,
                "transport_download_bytes": int(425_000 * max(elapsed, 1.0)),
                "transport_download_duration": int(elapsed * 1000),
                "transport_first_byte_latency": 70,
                "transport_segment_duration": 60_000,
                "transport_segments": max(1, int(elapsed // 2)),
                "transcoder_version": "",
                "vid_display_height": 360,
                "vid_display_width": 640,
                "video_buffer_size": 2.3,
                "video_codec": "avc1.4D4020",
                "video_decoder_name": "MediaSource",
                "video_session_id": self.video_session_id,
                "viewer_exemption_reason": None,
            }
        )
        return {"event": "minute-watched", "properties": props}


__all__ = [
    "BROWSER_UA",
    "PLAYER_CORE_VERSION",
    "SpadeContext",
    "WatchSession",
    "encode_spade_events",
    "iso_utc",
]
