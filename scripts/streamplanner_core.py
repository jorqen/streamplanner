# -*- coding: utf-8 -*-
"""Общие типы и оркестратор создания трансляций StreamPlanner."""
from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Mapping, Protocol


@dataclass(frozen=True)
class BroadcastInfo:
    platform: str
    broadcast_id: str
    admin_url: str
    created: bool


@dataclass(frozen=True)
class BroadcastState:
    broadcast_id: str
    scheduled_for: datetime.datetime | None
    preview: bool
    live: bool
    finished: bool
    recording_url: str | None


class LivePlatform(Protocol):
    name: str

    def export_settings(self, source_id: str) -> dict: ...
    def ensure_broadcast(
        self, template: dict, when: datetime.datetime, *, test: bool
    ) -> BroadcastInfo: ...
    def get_broadcast(self, broadcast_id: str) -> BroadcastState: ...
    def delete_broadcast(self, broadcast_id: str) -> None: ...


def create_broadcasts(
    platforms: Mapping[str, LivePlatform],
    template: dict,
    when: datetime.datetime,
    test: bool = False,
):
    results = {}
    errors = {}
    for name, platform in platforms.items():
        try:
            results[name] = platform.ensure_broadcast(template, when, test=test)
        except Exception as exc:
            errors[name] = str(exc)
    return results, errors
