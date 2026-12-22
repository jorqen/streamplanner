# StreamPlanner

**StreamPlanner** prepares and automates scheduled go-live for broadcasts on **YouTube**, **VK Video** and **RUTUBE** from reusable templates. It creates stream cards through platform APIs, updates the temporary VK stream key in OBS's multi-RTMP output configuration, and schedules go-live via native platform timers plus a one-shot Windows Task Scheduler job for YouTube. The operator starts and stops the live stream in OBS manually.

StreamPlanner — программа для подготовки трансляций по шаблонам и автоматического выхода карточек в эфир на трёх площадках (**YouTube**, **VK Video**, **RUTUBE**). Программа создаёт карточки через API, обновляет в OBS одноразовый ключ VK, ставит нативное расписание на площадках и планирует точный выход YouTube в эфир. Трансляция всегда ведётся оператором в OBS: StreamPlanner не заменяет OBS, не меняет его сцены и не запускает/не останавливает вещание в рабочем профиле сам.

Подробный боевой сценарий: [docs/SUNDAY-RUNBOOK.md](docs/SUNDAY-RUNBOOK.md) ·
Контекст проекта и правила: [AGENTS.md](AGENTS.md) ·
Состояние разработки: [docs/SESSION-HANDOFF.md](docs/SESSION-HANDOFF.md)

## Возможности

- **Единый цикл создания карточек** из шаблона (`streamplanner-config.json`, схема v2) на YouTube, VK Video и RUTUBE: повторное нажатие находит уже созданные карточки и не плодит дубли; `--test` создаёт карточки с доступом только по ссылке.
- **Точный выход в эфир по расписанию**: RUTUBE и VK стартуют нативными механизмами платформ (`push_auto_start` и `planned_at`); для YouTube кнопка создания регистрирует самоудаляющуюся разовую задачу Windows Task Scheduler (`WakeToRun`, `StartWhenAvailable`), которая вызывает официальный `liveBroadcasts.transition` в Data API v3.
- **Аккуратная интеграция с OBS**: `obs_targets.py` атомарно записывает новый одноразовый ключ в `obs-multi-rtmp.json` профиля «Трансляции» (выводы находятся по имени, `id` сохраняются, файл обновляется через временный файл с резервной копией). Если OBS открыт, но не вещает, он корректно закрывается и запускается заново только при смене ключа; при активном эфире программа возвращает явную ошибку. Постоянные ключи YouTube/RUTUBE и сцены рабочего профиля не меняются. Статус вещания и скрытая проверка используют официальный `obs-websocket` (localhost:4455).
- **Устойчивость к отсутствию потока в момент go-live**: если поток уже идёт — карточка сразу переводится в эфир; если потока ещё нет — включается автостарт по подаче потока (`enableAutoStart` для YouTube, снятие предпросмотра для VK, `push_auto_start` для RUTUBE).
- **Рабочий стол и CLI**: окно на `tkinter` («шаблон + дата/время + одна кнопка») вызывает CLI `streamplanner_setup.py` и показывает понятный итог, а сырые журналы пишутся в `logs/`.
- **Скрытая проверка автостарта**: `streamplanner_check.py` прогоняет жизненный цикл в отдельном тестовом профиле OBS перед боевым запуском новой схемы.

## Стек и требования

- **Платформа**: Windows (используются Windows Task Scheduler, `%LOCALAPPDATA%\StreamPlanner` и локальный OBS Studio с плагином `obs-websocket` на `localhost:4455`).
- **Python**: 3.10+ со стандартным `tkinter` и внешней зависимостью `requests` (единственный сторонний пакет в рантайме `scripts/`).
- **API и протоколы**: официальный YouTube Data API v3 (OAuth 2.0 Desktop-клиент с refresh-токеном), внутренние API VK Video и RUTUBE (по разрешению владельца), конфиг плагина OBS `obs-multi-rtmp` и официальный протокол `obs-websocket` (JSON поверх собственного WebSocket-клиента) для проверки статуса и скрытых тестов.
- **Хранение секретов**: токены и сессии лежат только в `%LOCALAPPDATA%\StreamPlanner\` (`youtube-oauth-client.json`, `youtube-token.json`, `vk-session.json`, `vk-api-token.json`, `rutube-session.json`) и в репозиторий не копируются. Пароль `obs-websocket` читается из конфига плагина OBS.

## Основные модули

| Файл | Назначение |
|---|---|
| `scripts/streamplanner_app.py` | Окно `tkinter`: выбор шаблона, даты и времени, запуск `create` и отображение понятного результата |
| `scripts/streamplanner_setup.py` | CLI `create` / `export`, идемпотентное создание карточек, обновление ключа VK в OBS, регистрация разовой задачи go-live |
| `scripts/streamplanner_core.py` | Типы `BroadcastInfo`/`BroadcastState`, протокол адаптера `LivePlatform` и оркестратор `create_broadcasts` |
| `scripts/streamplanner_templates.py` | Работа с шаблонами `streamplanner-config.json` |
| `scripts/youtube_live.py`, `scripts/youtube_oauth.py` | Адаптер официального YouTube Data API v3 и OAuth с обновлением refresh-токена |
| `scripts/vk_live.py`, `scripts/rutube_live.py` | Тонкие адаптеры внутренних API VK Video и RUTUBE с самообновлением сессий |
| `scripts/obs_stream.py`, `scripts/obs_targets.py` | Клиент `obs-websocket` (статус/старт/стоп для диагностики) и атомарное обновление выводов VK в `obs-multi-rtmp.json` с сохранением `id` |
| `scripts/streamplanner_golive.py` | Разовый runner вывода в эфир в назначенное время (вызывается планировщиком Windows) |
| `scripts/streamplanner_check.py` | Скрытая проверка нативного жизненного цикла эфира в тестовом профиле |

## Быстрый старт

1. Установите зависимости (нужен Python с `tkinter`):

   ```bat
   python -m pip install requests
   ```

2. Заполните секреты в `%LOCALAPPDATA%\StreamPlanner\` (`youtube-oauth-client.json` от OAuth Desktop-клиента Google Cloud, сессии VK и RUTUBE). Первичный захват сессий выполняется командами `python scripts/vk_live.py capture-tokens` и `python scripts/rutube_live.py capture-session` (для VK требуется браузер с входом в vkvideo.ru).

3. Убедитесь, что в OBS включён WebSocket-сервер (`Tools → WebSocket Server Settings`, порт 4455) и существует вывод для VK.

4. Запустите окно приложения или используйте CLI напрямую:

   ```bat
   cmd\streamplanner-app.cmd
   ```

   Эквивалент кнопки «Создать трансляции» из командной строки (шаблон `sunday` задан в `streamplanner-config.json`):

   ```bat
   python scripts\streamplanner_setup.py create --template sunday --when "2026-11-29 10:00"
   ```

   Для диагностики с карточками «только по ссылке» добавьте `--test`. Обёртка `cmd\streamplanner-setup.cmd` запускает тот же CLI.

5. В день эфира запустите вещание в OBS вручную: RUTUBE и VK выйдут в эфир нативно по расписанию, а YouTube выведет в эфир разовая задача планировщика (её можно запустить и вручную: `cmd\run-streamplanner-golive.cmd --when "YYYY-MM-DD HH:MM"`). Остановка вещания — вручную в OBS.

## Тесты

Тесты построены на стандартном `unittest` с подставными адаптерами и не создают реальных эфиров:

```bat
cmd\test.cmd
rem или эквивалент:
python -m unittest discover -s tests -v
```
