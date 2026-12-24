# StreamPlanner — краткое руководство

Создаёт карточки YouTube, VK Video и RUTUBE по шаблону и ставит разовую задачу
Windows, которая в назначенное время запускает эфир через API. Вещание ведётся
в OBS (профиль «Трансляции»).

## Запуск

1. Откройте StreamPlanner (ярлык на рабочем столе или `cmd\streamplanner-app.cmd`).
2. Выберите шаблон, дату и время, нажмите **«Создать трансляции»**.
   - Карточки на это время уже есть в `app-state.json` — откроются их страницы
     студий, дубликаты не создаются.
   - Иначе создаются карточки (VK — временный одноразовый слот с записью VOD),
     сохраняются ID, при необходимости обновляются ключи OBS и ставится задача
     `StreamPlanner-GoLive-YYYYMMDD-HHMM`. Сбой одной площадки или обложки не
     прерывает остальные шаги.
3. В день эфира запустите вещание в OBS. В назначенное время задача выполнит
   прямой API-запуск на всех площадках и самоудалится.

Журналы — в `logs/`. Локальная запись OBS — в `C:\Users\Админ\Videos`.

## Шаблон (`streamplanner-config.json`, версия 2)

- `common`: `title` (`{date}` заменяется на `ДД.ММ.ГГГГ`), `description`,
  `cover`, `start_time`, `access`.
- `youtube`: `stream_id` (постоянный поток), `category_id`.
- `vk`: `group_id`.
- `rutube`: `category_id`.

## Полезные команды

```bat
cmd\test.cmd
python tools\assemble_recording.py --since "2026-12-20 10:00" --output "C:\Users\Админ\Videos\итог.mkv"
python scripts\vk_live.py capture-tokens
python scripts\rutube_live.py capture-session
python scripts\youtube_oauth.py auth
```

## Модули (`scripts/`)

- `streamplanner_app.py` — окно (шаблон, дата, время, кнопки).
- `streamplanner_setup.py` — создание карточек, состояние, OBS, задача.
- `streamplanner_golive.py` — API-запуск эфира в назначенное время.
- `streamplanner_core.py`, `streamplanner_templates.py` — типы, `{date}`, конфиг.
- `http_api.py` — curl/Schannel с ретраями (до 10 с на запрос).
- `youtube_live.py` / `youtube_oauth.py`, `vk_live.py`, `rutube_live.py` — адаптеры.
- `obs_targets.py` — сверка и подмена ключей выводов в конфигах профиля OBS
  (с перезапуском OBS, только если ключи изменились).
- `wb.py` — клиент Kimi WebBridge для обновления сессий платформ. Работает с
  любым браузером, где подключено расширение Kimi WebBridge (если расширение уже
  подключено — новый браузер не запускается). Иначе запускает браузер из
  `STREAMPLANNER_BROWSER`, `%LOCALAPPDATA%\StreamPlanner\browser.json`
  (`{"command": "..."}`) или системный браузер по умолчанию. Карточки эфиров и
  повторный OAuth-вход YouTube открываются в браузере по умолчанию.

## Сеть

Топология и доступы — в `docs/NETWORK-INFRASTRUCTURE.md` (локальный файл, в git
не попадает). Настройки роутера и коммутатора без разрешения не менять.
