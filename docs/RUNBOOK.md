# StreamPlanner — краткое руководство

Создаёт карточки YouTube, VK Video и RUTUBE по шаблону и ставит разовую задачу
Windows, которая в назначенное время запускает эфир через API. Вещание ведётся
в OBS (профиль «Трансляции»).

## Запуск

1. Откройте StreamPlanner (ярлык на рабочем столе или `cmd\streamplanner-app.cmd`).
2. Выберите шаблон, дату и время, нажмите **«Создать трансляции»**.
   - Карточки на это время уже есть в `app-state.json` — дубликаты не создаются.
   - Иначе создаются карточки (VK — временный одноразовый слот с записью VOD),
     сохраняются ID, при необходимости обновляются ключи OBS и ставится задача
     `StreamPlanner-GoLive-YYYYMMDD-HHMM`. Сбой одной площадки или обложки не
     прерывает остальные шаги. Страницы студий в браузере программа не открывает.
3. В день эфира запустите вещание в OBS. В назначенное время задача параллельно
   выполнит API-запуск на всех площадках (без браузера, лимит задачи 5 минут) и
   самоудалится. Повторный запуск раз в минуту в течение 10 минут — защита от сбоя.

Журналы — в `logs/`. Локальная запись OBS пишется прямо на диск D — в папку
`D:\Записи OBS` (скрипт склейки по умолчанию ищет сегменты там же).
Превью лежат в `Documents\Превью и обложки`, медиа для сцен OBS — в
`Documents\Медиа для сцен OBS`, резервная копия настроек OBS — в `backup\obs-config`
внутри папки проекта.

## Работа без браузера (только API/HTTP)

Штатные `create` и `golive` никогда не запускают браузер и WebBridge:

- **YouTube**: официальный OAuth 2.0 — `access_token` обновляется POST-запросом по
  `refresh_token`. Повторный вход только явной командой:
  - `python scripts/youtube_oauth.py auth` — страница Google открывается в
    браузере по умолчанию, вход подтверждается вручную (без WebBridge);
  - `python scripts/youtube_oauth.py auth --assisted` — автопрохождение согласия
    через WebBridge (расширение Kimi должно быть подключено в любом браузере).
- **VK**: `live_token` (30 суток) кэшируется и обновляется через `web_token`, а
  сам `web_token` запрашивается HTTP POST по сохранённым cookies (`remixsid`).
  Обложка ставится через `vk-api` `VkUpload.thumb_video` с HTTP-токеном видео
  (`app_id=52461373`) и жёстким HTTP-таймаутом сессии (10/30 с). Команды:
  - `python scripts/vk_live.py refresh-session` — чистое HTTP-обновление без браузера;
  - `python scripts/vk_live.py capture-tokens` — редкий ручной перезахват cookies
    из браузера через WebBridge (если cookies истекли или сменился пароль VK).
- **RUTUBE**: `jwt` обновляется Multipass HTTP-запросом, ротация `refreshToken`
  сохраняется автоматически. Только если refresh-сессия полностью отозвана —
  один раз явная команда `python scripts/rutube_live.py capture-session`.

### Известные компромиссы

1. Пока OAuth-приложение Google Cloud (`assist-420709`) в статусе **Testing**,
   Google выдаёт refresh-токен на **7 суток** (после переноса в **Production**
   срок не ограничен, кроме 6 месяцев простоя/отзыва доступа). Перевод в Production
   в Google Cloud Console требует включённой 2FA на аккаунте владельца проекта.
2. Полный отзыв сессий (смена пароля аккаунта, ручной выход, истечение `remixsid`
   в VK через месяцы) невозможно обойти чистым API без хранения паролей и ввода 2FA —
   тогда запускается одна из явных команд перезахвата выше. Во время эфира (`golive`)
   браузер не открывается никогда.

## Шаблон (`streamplanner-config.json`, версия 2)

- `common`: `title` (`{date}` заменяется на `ДД.ММ.ГГГГ`), `description`,
  `cover`, `start_time`, `access`.
- `youtube`: `stream_id` (постоянный поток), `category_id`.
- `vk`: `group_id`.
- `rutube`: `category_id`.

## Полезные команды

```bat
cmd\test.cmd
python tools\assemble_recording.py --since "2026-12-20 10:00" --output "D:\Записи OBS\итог.mkv"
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
  (`{"command": "..."}`) или системный браузер по умолчанию.
  Только явная команда `youtube_oauth.py auth` открывает страницу Google в
  браузере по умолчанию; штатные создание и запуск эфира браузер не открывают.

## Сеть

Топология и доступы — в `docs/NETWORK-INFRASTRUCTURE.md` (локальный файл, в git
не попадает). Настройки роутера и коммутатора без разрешения не менять.
