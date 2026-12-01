<!-- From: C:/Users/Админ/Documents/Projects/Трансляция/AGENTS.md -->
# StreamPlanner — программа подготовки и автоматического вывода трансляций

Сначала прочитай `docs/SESSION-HANDOFF.md` и `docs/SUNDAY-RUNBOOK.md`. Текущая
модель (28.11.2026): программа с шаблонами (`streamplanner-config.json` v2)
создаёт карточки YouTube, VK и RUTUBE через единый интерфейс адаптеров
(`streamplanner_core.LivePlatform`); окно — шаблон, дата, время и одна кнопка.
Основной сценарий обновляет в OBS только одноразовый ключ VK через
`obs_targets.update_vk_target` (по имени вывода, с сохранением `id`); ключи
YouTube и RUTUBE постоянные. После боевого создания карточек их страницы
студий открываются в браузере по умолчанию обычными вкладками
(`streamplanner_setup.open_stream_cards`, без групп вкладок; в режиме
`--test` браузер не открывается). Нативный запуск по
расписанию подтверждён для RUTUBE (`push_auto_start=true` + `planned_start_time`)
и VK (`is_temporary=true` + `planned_at`, одноразовый ключ). YouTube
(`enableAutoStart` стартует по потоку, не по времени) выводится в эфир разовой
задачей планировщика через официальный Data API v3 (`liveBroadcasts.transition`
в `streamplanner_golive.py`). Данные: `%LOCALAPPDATA%\StreamPlanner`; журналы —
в `logs/` рядом с проектом.

- Цель: карточки с предпросмотром заранее, вещание в OBS в день эфира,
  переход платформ в эфир ровно в выбранное время (RUTUBE и VK — сами платформы,
  YouTube — go-live по API), остановка вручную в OBS.
- Не меняй сцены, NDI, DistroAV и другие интеграции рабочего профиля OBS
  `Трансляции`; ключи YouTube/RUTUBE не меняй. Ключ VK обновляй только через
  `obs_targets.update_vk_target` (по имени, с сохранением `id`). Тесты только
  в профиле `Тест автозапуска`. В конфиге плагина `obs-websocket` включён сервер
  (localhost:4455). Выводы с новыми/дублирующимися `id` не работают (24.11).
- Управляй вещанием OBS только через официальный API `obs-websocket`
  (`obs_stream.py`, `streamplanner_check.py`, `streamplanner_golive.py`).
  Одноразовый ключ VK обновляй через `obs_targets.py`; закрытие/запуск OBS при
  обновлении выполняется только когда вещание выключено.
- Для исследования и диагностики веб-студий используй браузер пользователя с уже
  существующими входами через Kimi WebBridge; не проси отдельный вход во
  встроенном браузере Kimi Code. Создание и публикация карточек — только по
  отдельному подтверждению пользователя.
- YouTube — официальный Data API v3 (OAuth Desktop-клиент, refresh-токен в
  `%LOCALAPPDATA%/StreamPlanner/youtube-token.json`; обновление без браузера);
  go-live — прямой вызов `liveBroadcasts.transition` (webhook Apps Script
  удалён 28.11). VK и RUTUBE: публичных
  официальных API нет — по разрешению пользователя (20.11.2026) используются
  внутренние API (`vk_live.py`, `rutube_live.py`). Не вызывай иные
  неофициальные API без разрешения пользователя.
- Сроки токенов (28.11): VK live-токен — 30 дней, при истечении `VKLive` сам
  перезахватывает его через браузер (WebBridge + Chrome с входом в vkvideo.ru);
  ручной перезахват — `python scripts/vk_live.py capture-tokens`. refresh-grant
  apisdk не поддерживается платформой (400). Официальный `vk-api-token.json`
  — бессрочный, RUTUBE — авторефреш, YouTube — refresh-токен без срока.
- Готовые библиотеки использовать там, где они есть: `vk-api` (PyPI) — для
  официальных методов VK; для внутренних API платформ готовых библиотек нет —
  собственные тонкие модули проекта.
- Любые изменения логики покрывай тестами (`tests/`, запуск `cmd\test.cmd`
  или `python -m unittest discover -s tests`); перед боевым прогоном новой
  схемы — скрытая проверка (`streamplanner_check.py`), тестовые карточки
  строго с доступом только по ссылке. Описание VK передаётся через
  `vk_description`, обложка — официальные `video.getThumbUploadUrl` и
  `video.saveUploadedThumb` с привязкой `cover_image_id` к live-слоту.
- Не создавай публичные эфиры, посты Telegram и не отзывай ключи без
  отдельного подтверждения пользователя.
- Не выводи и не записывай в документацию/логи RTMP-ключи, cookies,
  OAuth-токены, приватные ссылки и секретный webhook.
- Секреты — только в `%LOCALAPPDATA%/StreamPlanner/`: `youtube-oauth-client.json`,
  `youtube-token.json`, `youtube-webhook.txt`, `vk-session.json`,
  `vk-api-token.json`, `rutube-session.json`. Не копируй их в проект.
- Не создавай еженедельные или иные автоматические задачи планировщика без
  явной просьбы пользователя. Разовая задача вывода в эфир создаётся кнопкой
  «Создать трансляции» (XML с `WakeToRun`/`StartWhenAvailable`) и
  самоудаляется после запуска;
  нативный старт YouTube по времени не работает, для VK — одноразовый ключ.
