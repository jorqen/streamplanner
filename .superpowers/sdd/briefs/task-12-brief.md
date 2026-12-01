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

### Task 12: Удаление старой схемы и документация

**Files:**
- Delete after native acceptance: `apps-script/Code.gs`, `apps-script/appsscript.json`
- Delete after native acceptance: `scripts/youtube_go_live.py`, `scripts/streamplanner_golive.py`, `scripts/streamplanner_morning.py`
- Delete after native acceptance: `cmd/run-youtube-go-live.cmd`, `cmd/run-streamplanner-golive.cmd`, `cmd/streamplanner-morning.cmd`
- Modify: `AGENTS.md`, `docs/SUNDAY-RUNBOOK.md`, `docs/SESSION-HANDOFF.md`
- Test: все `tests/`

- [ ] **Step 1: Найти оставшиеся ссылки на старую схему**

Run: `python -c "from pathlib import Path; terms=('streamplanner_golive','youtube_go_live','streamplanner_morning','Apps Script','schedule-golive'); [print(p, i, line.strip()) for p in Path('.').rglob('*') if p.is_file() and p.suffix in ('.py','.cmd','.md','.json','.gs') for i,line in enumerate(p.read_text(encoding='utf-8',errors='ignore').splitlines(),1) if any(t in line for t in terms)]"`
Expected: ссылки остаются только в исторических планах/спецификациях либо удаляются вместе со старыми файлами.

- [ ] **Step 2: Удалить старую схему после успешной нативной приёмки**

Удалить перечисленные файлы. `obs_stream.py` оставить только для `streamplanner_check.py`; `wb.py` оставить для обновления сессий VK/RUTUBE. Не отзывать OAuth, webhook и ключи на платформах без отдельного подтверждения. Удалённый локальный webhook больше не вызывается; облачный Apps Script не активировать и не изменять.

- [ ] **Step 3: Обновить документацию**

В `AGENTS.md` и RUNBOOK зафиксировать: несколько шаблонов, одна кнопка создания, официальный YouTube Data API, нативные старт/стоп, отсутствие fallback и планировщика. В HANDOFF записать фактические результаты по каждой площадке и неперенесённые поля, если экспорт их обнаружил. Секреты и приватные ссылки не включать.

- [ ] **Step 4: Финальная проверка**

Run: `cmd\test.cmd`
Expected: все тесты `OK`.

Run: `python -m py_compile scripts/streamplanner_templates.py scripts/streamplanner_core.py scripts/youtube_oauth.py scripts/youtube_live.py scripts/vk_live.py scripts/rutube_live.py scripts/streamplanner_setup.py scripts/streamplanner_app.py scripts/streamplanner_check.py`
Expected: код 0.

Run: `python -c "from pathlib import Path; files=[Path('scripts/streamplanner_app.py'),Path('scripts/streamplanner_setup.py'),Path('scripts/streamplanner_core.py')]; text='\n'.join(p.read_text(encoding='utf-8') for p in files); forbidden=('StartStream','StopStream','obs-multi-rtmp','schtasks','streamplanner_golive','youtube_go_live'); assert not any(x in text for x in forbidden); print('main path: no OBS, no scheduler, no go-live')"`
Expected: `main path: no OBS, no scheduler, no go-live`.

Проверить пользовательский сценарий: выбрать каждый шаблон, дату и время, создать три карточки, повторить создание, дождаться нативного эфира, остановить поток и увидеть завершённые записи на всех каналах.
