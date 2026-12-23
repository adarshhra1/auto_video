"""Twitch EventSub WebSocket live chat ingestion (`channel.chat.message`).

Requires a user access token with `user:read:chat` and uses the same user id
for both the subscribed chat reader and the broadcaster (the authorized user
joins their own channel). Events are written as JSONL aligned to capture time.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx

from clipper.paths import iso_utc

EVENTSUB_WS_URL = "wss://eventsub.wss.twitch.tv/ws"
SUBSCRIPTIONS_URL = "https://api.twitch.tv/helix/eventsub/subscriptions"
SUBSCRIPTION_TYPE = "channel.chat.message"
SUBSCRIPTION_VERSION = "1"


def parse_chat_notification(payload: dict[str, Any], start_wall: float | None = None,
                            received_wall: float | None = None) -> dict[str, Any] | None:
    event = payload.get("event") or {}
    if not event:
        payload = payload.get("payload") or {}
        event = payload.get("event") or {}
    message = event.get("message") or {}
    text = str(message.get("text") or "").strip()
    if not text:
        return None
    chatter = event.get("chatter_user_login") or event.get("chatter_user_name") or "anonymous"
    start = start_wall if start_wall is not None else (received_wall or time.time())
    now = received_wall if received_wall is not None else time.time()
    offset = max(0.0, now - start)
    emotes = []
    for frag in message.get("fragments") or []:
        if isinstance(frag, dict) and frag.get("emote"):
            emote = frag["emote"]
            emotes.append(str(emote.get("id") or emote.get("name") or "emote") if isinstance(emote, dict) else str(emote))
    return {
        "id": event.get("message_id"),
        "ts": iso_utc(datetime.fromtimestamp(start + offset, tz=timezone.utc)),
        "offset_seconds": round(offset, 3),
        "user": str(chatter),
        "text": text,
        "emotes": emotes,
        "source": "twitch_eventsub_chat",
        "broadcaster_user_id": event.get("broadcaster_user_id"),
        "broadcaster_user_login": event.get("broadcaster_user_login"),
    }


def create_chat_subscription(
    client_id: str,
    user_access_token: str,
    session_id: str,
    broadcaster_user_id: str,
    user_id: str | None = None,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    client = http_client or httpx.Client(timeout=15.0)
    try:
        resp = client.post(
            SUBSCRIPTIONS_URL,
            headers={
                "Client-Id": client_id,
                "Authorization": f"Bearer {user_access_token}",
                "Content-Type": "application/json",
            },
            json={
                "type": SUBSCRIPTION_TYPE,
                "version": SUBSCRIPTION_VERSION,
                "condition": {
                    "broadcaster_user_id": str(broadcaster_user_id),
                    "user_id": str(user_id or broadcaster_user_id),
                },
                "transport": {"method": "websocket", "session_id": session_id},
            },
        )
    finally:
        if http_client is None:
            client.close()
    if resp.status_code >= 400:
        raise RuntimeError(f"EventSub subscription failed HTTP {resp.status_code}: {resp.text[:240]}")
    return resp.json() if resp.content else {}


class EventSubChatRecorder(threading.Thread):
    """Background live chat recorder; failures are reported, never fatal to capture."""

    def __init__(
        self,
        client_id: str,
        user_access_token: str,
        user_id: str,
        broadcaster_user_id: str,
        output_path: Path,
        start_wall: float | None = None,
        ws_url: str = EVENTSUB_WS_URL,
        http_client: httpx.Client | None = None,
        ws_factory: Callable[..., Any] | None = None,
        max_seconds: float | None = None,
    ):
        super().__init__(daemon=True)
        self.client_id = client_id
        self.user_access_token = user_access_token
        self.user_id = str(user_id)
        self.broadcaster_user_id = str(broadcaster_user_id)
        self.output_path = Path(output_path)
        self.start_wall = start_wall if start_wall is not None else time.time()
        self.ws_url = ws_url
        self.http_client = http_client
        self.ws_factory = ws_factory
        self.max_seconds = max_seconds
        self.stop_event = threading.Event()
        self.status = "initializing"
        self.subscribed = False
        self.events_written = 0
        self.error: str | None = None
        self.session_id: str | None = None

    def stop(self, timeout: float = 5.0) -> None:
        self.stop_event.set()
        if self.is_alive():
            self.join(timeout=timeout)

    def _handle_payload(self, payload: dict[str, Any], handle) -> None:
        metadata = payload.get("metadata") or {}
        msg_type = metadata.get("message_type") or payload.get("metadata", {}).get("message_type")
        if msg_type == "session_welcome":
            session = (payload.get("payload") or {}).get("session") or {}
            session_id = session.get("id")
            if not session_id:
                return
            self.session_id = str(session_id)
            create_chat_subscription(
                self.client_id, self.user_access_token, self.session_id,
                self.broadcaster_user_id, self.user_id, http_client=self.http_client,
            )
            self.subscribed = True
            self.status = "subscribed"
        elif msg_type == "notification":
            event = parse_chat_notification(payload, start_wall=self.start_wall)
            if not event:
                return
            self.output_path.parent.mkdir(parents=True, exist_ok=True)
            with self.output_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
            self.events_written += 1
        elif msg_type == "session_reconnect":
            self.status = "reconnect_requested"
        elif msg_type == "revocation":
            self.status = "revoked"
            self.error = "eventsub subscription revoked"

    def run(self) -> None:
        ws_factory = self.ws_factory
        if ws_factory is None:
            from websockets.sync.client import connect as ws_factory  # type: ignore
        started = time.time()
        try:
            with ws_factory(self.ws_url, open_timeout=15, close_timeout=2) as ws:
                self.status = "connected"
                while not self.stop_event.is_set():
                    if self.max_seconds is not None and time.time() - started > self.max_seconds:
                        break
                    try:
                        raw = ws.recv(timeout=1.0)
                    except TimeoutError:
                        continue
                    except Exception as exc:
                        if self.stop_event.is_set():
                            break
                        # websockets raises ConnectionClosed on normal close/stop
                        if type(exc).__name__ in {"ConnectionClosed", "ConnectionClosedOK", "ConnectionClosedError"}:
                            break
                        raise
                    if raw is None:
                        break
                    try:
                        payload = json.loads(raw if isinstance(raw, str) else raw.decode("utf-8"))
                    except Exception:
                        continue
                    self._handle_payload(payload, ws)
                if self.status in {"connected", "subscribed"}:
                    self.status = "stopped"
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {str(exc)[:200]}"
            self.status = "failed"
