# -*- coding: utf-8 -*-
"""Общие типы и оркестратор прямого создания трансляций StreamPlanner."""
from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Mapping, Protocol


@dataclass(frozen=True)
class BroadcastInfo:
    platform: str
    broadcast_id: str
    admin_url: str
    created: bool = True


class LivePlatform(Protocol):
    name: str

    def create_broadcast(
        self, template: dict, when: datetime.datetime
    ) -> BroadcastInfo: ...
    def credentials(self, broadcast_id: str) -> tuple[str, str]: ...
    def go_live(self, broadcast_id: str) -> None: ...


_PLATFORM_TITLES = {"youtube": "YouTube", "vk": "VK Video", "rutube": "RUTUBE"}

_FRIENDLY_RULES = (
    (("не тот аккаунт",), "в браузере открыт другой аккаунт Google — войдите в аккаунт канала трансляций."),
    (("invalid_grant", "oauth", "не удалось обновить токен", "код авторизации"),
     "вход в аккаунт Google не подтверждён. Повторите создание — программа "
     "сама откроет страницу входа Google в браузере."),
    (("сессия rutube недействительна", "сессия не найдена", "sessionexpired",
      "refresh token"),
     "вход в студию RUTUBE истёк. Обновите сессию командой rutube_live.py capture-session "
     "(вход на studio.rutube.ru) — дальше токены обновляются по API."),
    (("сессия vk", "vkvideo", "capture-tokens"),
     "сессия VK истекла. Выполните vk_live.py refresh-session (vkvideo.ru), а при неудаче — "
     "один раз vk_live.py capture-tokens; дальше токены обновляются по HTTP."),
    (("apierror", "connectionerror", "connectionreset", "10054", "timed out",
      "timeout", "сеть:", "failed to establish", "name resolution", "curl:"),
     "нет связи с площадкой. Проверьте интернет и повторите."),
)


def friendly_error(platform, message):
    text = str(message or "")
    low = text.lower()
    for markers, friendly in _FRIENDLY_RULES:
        if any(marker in low for marker in markers):
            return friendly
    return text


def platform_title(name):
    return _PLATFORM_TITLES.get(name, name.capitalize())


def format_title(template: dict, when: datetime.datetime) -> str:
    return template["common"]["title"].replace("{date}", when.strftime("%d.%m.%Y"))


def create_broadcasts(
    platforms: Mapping[str, LivePlatform],
    template: dict,
    when: datetime.datetime,
    existing: Mapping[str, BroadcastInfo] | None = None,
    on_progress=None,
):
    """Создать недостающие карточки на платформах (существующие ID из
    app-state.json переиспользуются без повторного создания)."""
    results = dict(existing or {})
    errors = {}
    for name, platform in platforms.items():
        if name in results:
            if on_progress:
                on_progress(name, "done", results[name])
            continue
        if on_progress:
            on_progress(name, "start", None)
        try:
            results[name] = platform.create_broadcast(template, when)
        except Exception as exc:  # noqa: BLE001 — статус по каждой площадке
            errors[name] = str(exc)
            if on_progress:
                on_progress(name, "error", friendly_error(name, exc))
        else:
            if on_progress:
                on_progress(name, "done", results[name])
    return results, errors
