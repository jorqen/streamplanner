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

### Task 11: Скрытая сквозная приёмка на платформах

**Files:**
- Verify only: `streamplanner-config.json`, `scripts/streamplanner_check.py`
- Evidence: вывод состояния без ключей и приватных URL

- [ ] **Step 1: Проверить безопасность перед запуском**

Run: `python -m unittest discover -s tests -v`
Expected: все локальные тесты `OK`.

Run: `python -c "import json; d=json.load(open('streamplanner-config.json',encoding='utf-8')); t=d['templates'][0]; assert t['common']['cover']; assert t['youtube']['stream_id']; assert t['youtube']['auto_stop']; assert t['rutube']['save_stream']; assert t['vk']['wallpost'] and t['vk']['notify'] and t['vk']['record']; print('template ok')"`
Expected: `template ok`.

Убедиться, что рабочий эфир завершён и OBS закрыт. Получить отдельное подтверждение пользователя на скрытый поток. Не запускать проверку во время боевого OBS.

- [ ] **Step 2: Проверить создание без потока и идемпотентность**

Run: `python scripts/streamplanner_setup.py create --template sunday --when "2026-11-29 10:00" --test`
Затем повторить ту же команду.

Expected: обе команды возвращают одинаковые ID; вторая сообщает `created=false`; ни OBS, ни существующие карточки не изменяются. Карточки имеют доступ по ссылке для диагностики, а не публичный боевой анонс.

- [ ] **Step 3: Проверить нативный запуск и завершение**

Run: `python scripts/streamplanner_check.py --template sunday --when "2026-11-29 10:00"`

Expected:
- до времени: `preview=true`, `live=false` на всех площадках;
- после времени: `live=true` без `transition`, `start_stream`, `go_live` и планировщика;
- после остановки тестового OBS: `finished=true` не позднее 15 минут;
- после обработки: `recording_url` присутствует; URL не печатается;
- тестовые карточки удалены, OBS и его конфиги восстановлены.

Если любая площадка запускается раньше, не запускается или не завершается нативно, записать её нормализованные состояния и время в `docs/SESSION-HANDOFF.md`, остановить внедрение новой схемы для этой площадки. Fallback не добавлять; старую рабочую схему не удалять.

- [ ] **Step 4: Включить проверенные нативные параметры**

Для YouTube и RUTUBE выставить `auto_start=true` только при успешном пункте 3. Для VK сохранить проверенные `planned_at`/preview/native fields. Повторить локальные тесты.

Expected: основной сценарий содержит только API-создание, а платформенный автозапуск подтверждён фактически.
