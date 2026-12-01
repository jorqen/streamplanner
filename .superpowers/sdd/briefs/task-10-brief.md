# StreamPlanner Native API Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Создать простую программу с несколькими шаблонами, которая через единый API-интерфейс создаёт карточки YouTube, VK и RUTUBE, а запуск, завершение и сохранение эфира выполняют сами платформы.

**Architecture:** Общий оркестратор вызывает три адаптера `LivePlatform`: новый `YouTubePlatform` через официальный YouTube Data API v3 и существующие низкоуровневые клиенты VK/RUTUBE. Шаблоны и ID событий хранятся локально без секретов; OBS и планировщик не участвуют в основном сценарии. Нативные запуск и завершение включаются только после скрытой сквозной проверки.

**Tech Stack:** Python 3, стандартная библиотека, `requests`, `tkinter`, `unittest`, YouTube Data API v3, существующие внутренние API VK Video и RUTUBE Studio.

## Global Constraints

- Основной сценарий не импортирует OBS, не читает/записывает его конфиг и не вызывает `StartStream`/`StopStream`.
- Fallback, webhook, Apps Script, разовые go-live задачи и наблюдатели за OBS не реализуются.
- Запуск и завершение выполняют только платформы; неподтверждённая возможность блокирует приёмку, а не заменяется обходным кодом.
- Тестовые карточки строго с доступом по ссылке; поток только в профиле OBS «Тест автозапуска».
- Рабочий профиль «Трансляции», его сцены, ключи и интеграции не изменяются.
- Секреты хранятся только в `%LOCALAPPDATA%/StreamPlanner/`; ключи, токены, cookies и приватные URL не печатаются.
- VK: пост, уведомления, предпросмотр и запись включены; YouTube: monitor preview, запись и `enableAutoStop=true`; RUTUBE: предпросмотр и `save_stream=true`.
- Основной интерфейс содержит только шаблон, дату, время, одну кнопку создания и журнал.
- Тесты: `cmd\test.cmd` или `python -m unittest discover -s tests -v`.
- Проект не является Git-репозиторием. Git не инициализировать без отдельной просьбы; шаги commit опущены.

### Task 10: Отдельная диагностика нативного жизненного цикла

**Files:**
- Create: `scripts/streamplanner_check.py`
- Test: `tests/test_native_check.py`
- Uses: `scripts/obs_stream.py` только здесь

**Interfaces:**
- `python scripts/streamplanner_check.py --template sunday --when "YYYY-MM-DD HH:MM"`.
- `run_native_check(platforms, template, when, obs, wait=wait_for)`: создаёт скрытые карточки, не вызывает переходы и проверяет полный цикл.

- [ ] **Step 1: Написать тест запрета API-переходов и очистки**

```python
import datetime
import unittest
from unittest import mock
from streamplanner_check import run_native_check
from streamplanner_core import BroadcastInfo


class TestNativeCheck(unittest.TestCase):
    def test_no_manual_transition_and_cleanup_on_early_live(self):
        platform = mock.Mock()
        platform.name = "youtube"
        platform.ensure_broadcast.return_value = BroadcastInfo("youtube", "id-1", "admin", True)
        platform.get_broadcast.return_value = mock.Mock(preview=True, live=True,
                                                        finished=False, recording_url=None)
        obs = mock.Mock()
        wait = mock.Mock()
        template = {"id": "sunday", "common": {"title": "T"}, "youtube": {},
                    "vk": {}, "rutube": {}}
        with self.assertRaisesRegex(RuntimeError, "раньше расписания"):
            run_native_check({"youtube": platform}, template,
                             datetime.datetime(2026, 11, 29, 10, 0), obs, wait=wait)
        platform.ensure_broadcast.assert_called_once()
        platform.delete_broadcast.assert_called_once_with("id-1")
        platform.start_broadcast.assert_not_called()
        platform.stop_broadcast.assert_not_called()
```

- [ ] **Step 2: Запустить тест**

Run: `python -m unittest tests.test_native_check -v`
Expected: модуль отсутствует.

- [ ] **Step 3: Реализовать диагностику**

```python
import datetime
import time


def wait_for(read, predicate, timeout, interval=10):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = read()
        if predicate(last):
            return last
        time.sleep(interval)
    raise RuntimeError("Таймаут ожидания; последнее состояние: %r" % (last,))


def run_native_check(platforms, template, when, obs, wait=wait_for):
    created = {}

    def read_states():
        return {name: platform.get_broadcast(info.broadcast_id)
                for name, platform in platforms.items()
                for info in (created[name],)}

    def read_before_schedule():
        states = read_states()
        for name, state in states.items():
            if state.live:
                raise RuntimeError(name + ": эфир начался раньше расписания")
            if not state.preview:
                raise RuntimeError(name + ": предпросмотр не работает")
        return states

    try:
        for name, platform in platforms.items():
            created[name] = platform.ensure_broadcast(template, when, test=True)
        obs.start_test_stream()
        read_before_schedule()
        remaining = max(0, (when - datetime.datetime.now()).total_seconds())
        wait(read_before_schedule,
             lambda states: datetime.datetime.now() >= when, remaining + 1, 10)
        wait(read_states, lambda states: all(state.live for state in states.values()), 120, 5)
        obs.stop_test_stream()
        for name, platform in platforms.items():
            info = created[name]
            wait(lambda p=platform, i=info: p.get_broadcast(i.broadcast_id),
                 lambda state: state.finished, 900, 30)
            wait(lambda p=platform, i=info: p.get_broadcast(i.broadcast_id),
                 lambda state: bool(state.recording_url), 3600, 60)
    finally:
        obs.restore_after_test()
        for name, info in created.items():
            platforms[name].delete_broadcast(info.broadcast_id)
```

CLI выставляет нативные флаги в копии шаблона перед вызовом. Совместное ожидание не сдвигает площадки друг за другом. До запуска проверяется, что OBS полностью закрыт. Используются только тестовый профиль и тестовые ключи; конфиги делаются резервно и восстанавливаются в `finally`. Рабочий `permkey` не привязывается. Никаких вызовов платформенного перехода нет.

- [ ] **Step 4: Прогнать тест диагностики**

Run: `python -m unittest tests.test_native_check -v`
Expected: PASS, OBS и сеть замоканы.
