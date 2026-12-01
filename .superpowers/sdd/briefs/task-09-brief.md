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

### Task 9: Минимальное окно

**Files:**
- Modify: `scripts/streamplanner_app.py`
- Test: `tests/test_app.py`

**Interfaces:**
- Команда приложения: `[sys.executable, "streamplanner_setup.py", "create", "--template", template_id, "--when", "YYYY-MM-DD HH:MM"]`.

- [ ] **Step 1: Написать тест команды и значений по умолчанию**

```python
import datetime
import unittest
from streamplanner_app import build_create_command, initial_values


class TestApp(unittest.TestCase):
    def test_command_uses_selected_template(self):
        command = build_create_command("special", datetime.datetime(2026, 11, 30, 18, 30))
        self.assertEqual(command[-5:], ["create", "--template", "special", "--when", "2026-11-30 18:30"])
        self.assertNotIn("--schedule-golive", command)

    def test_last_template_is_used(self):
        config = {"templates": [{"id": "sunday", "name": "Воскресное",
                                  "common": {"start_time": "10:00"}},
                                 {"id": "special", "name": "Особое",
                                  "common": {"start_time": "18:30"}}]}
        values = initial_values(config, {"last_template": "special"})
        self.assertEqual(values["template_id"], "special")
        self.assertEqual(values["time"], "18:30")
        self.assertRegex(values["date"], r"^\d{2}\.\d{2}\.\d{4}$")
```

- [ ] **Step 2: Запустить тест**

Run: `python -m unittest tests.test_app -v`
Expected: функции отсутствуют.

- [ ] **Step 3: Заменить окно минимальной реализацией**

Оставить `ttk.Combobox` шаблонов, два `ttk.Entry`, `ttk.Button` и `tk.Text`. При инициализации только читать конфиг и state, не вызывать `refresh`, платформенные API или OBS. Worker выполняет команду создания и возвращает stdout в журнал. После завершения кнопка разблокируется; автоматического обновления карточек нет.

Реализовать чистые функции:

```python
import datetime
import sys


def build_create_command(template_id, when):
    return [sys.executable, "streamplanner_setup.py", "create",
            "--template", template_id, "--when", when.strftime("%Y-%m-%d %H:%M")]


def initial_values(config, state):
    selected = state.get("last_template", config["templates"][0]["id"])
    template = next(item for item in config["templates"] if item["id"] == selected)
    last = state.get("last_when")
    when = datetime.datetime.fromisoformat(last) if last else next_sunday(template["common"]["start_time"])
    return {"template_id": selected, "date": when.strftime("%d.%m.%Y"),
            "time": when.strftime("%H:%M")}
```

Удалить `find_cards`, `obs_keys`, `scheduled_golive`, `run_golive_now`, `run_test`, `run_start`, `run_stop`, `open_links`, `refresh` и связанные виджеты.

- [ ] **Step 4: Прогнать тесты окна и статическую проверку**

Run: `python -m unittest tests.test_app -v`
Expected: 2 теста, `OK`.

Run: `python -m py_compile scripts/streamplanner_app.py scripts/streamplanner_setup.py`
Expected: код 0.
