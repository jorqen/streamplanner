# 2026-11-20 — SundayStreams Autopilot: полностью автоматические воскресные трансляции

## Цель (сформулировано пользователем)

Десктопная программа, которая без участия оператора:
1. Создаёт запланированные карточки с параметрами из конфига на всех 3 площадках (YouTube, VK, RUTUBE).
2. Подставляет свежие ключи VK/RUTUBE в OBS.
3. Запускает предпросмотр, видный только организатору (зрителям видно «начало в X»).
4. В заданное в программе время сама начинает вещание.
Ничего больше. Никаких публичных постов, отзыва ключей и т.п. без отдельного подтверждения.

## Выводы исследования (2026-11-20)

- Готового open-source решения под связку YouTube+VK+RUTUBE нет.
  Postiz — VK требует VK Business + верификацию, RUTUBE отсутствует (провальный опыт).
  Self-hosted restream (nginx-rtmp) — только ретрансляция, не создание карточек.
- OBS-плагины (Advanced Scene Switcher и др.) не создают события на платформах
  и не получают ключи — внешняя программа обязательна.
- VK: официальное открытое API (анонс 2022, Хабр):
  video.save(live=1) → карточка; video.startStreaming → RTMP-адрес+ключ;
  video.stopStreaming. Библиотека: vk-api (PyPI, подтверждена 11.10.1,
  поддерживает Python 3.13, установлена в систему 20.11.2026).
  Пользователь 20.11.2026 разрешил неофициальные API и потребовал готовые
  библиотеки там, где они есть.
- RUTUBE: публичного API нет. Готовой Python-библиотеки нет, но найден
  RutubeBrowserClient (github.com/t3chn0pr13st, C#, обновлён 31.10.2026) —
  полный контракт внутреннего JSON API студии, переносим в Python:
  - база https://studio.rutube.ru/api/, auth: куки jwt+refreshToken,
    Authorization: Bearer; обновление POST /multipass/api/v3/accounts/token/;
  - создание POST v2/video/create/stream/ {stream_status:"wait", title,
    description, category(id), is_adult, is_hidden, planned_start_time(ISO),
    push_auto_start:true} → video(id), input_key_gen (ключ),
    input_servers.primary (rtmp://…/live_push);
  - карточка GET v2/video/stream/{id}/; список GET v2/video/stream/owner/
    ?stream_status=wait,actual,...; удаление POST {stream_status:"deleted"};
  - категории GET v2/video/categories/; постоянный ключ
    POST v1/video/stream/{id}/permkey/ {is_active:true}.
- YouTube: текущая схема wb.py + Apps Script webhook доказанно надёжна — оставляем.
- OBS-плагины, создающие карточки/получающие ключи платформ, отсутствуют
  (проверено повторно 20.11.2026): obs-multi-rtmp — только ретрансляция,
  внешняя программа обязательна. Разрешения на неофициальные API получены.

## Архитектура (итоговая, 20.11 вечер — отличия от исследования)

- VK: официальный путь закрыт (VK ID не выдаёт VK API токен, `video.startStreaming`
  → «Unknown method passed» для всех доступных токенов). Используем внутренний API
  live.vkvideo.ru (разрешение пользователя): oauth-обмен, создание (planned_at,
  доступ по ссылке, предпросмотр), чтение ключа, удаление; идемпотентность через
  официальный video.get (бессрочный пользовательский токен implicit flow) +
  video.getByIds (`vk_live_slot_url`). Модуль `vk_live.py`, сессии в
  %LOCALAPPDATA%\SundayStreams (vk-session.json, vk-api-token.json).
- RUTUBE: `rutube_live.py` — внутренний JSON API студии (контракт зафиксирован
  живыми снимками 20.11; push_auto_start включается отдельным вызовом после
  создания). Сессия rutube-session.json, обновление через multipass.
- `sunday_setup.py` — VK/RUTUBE через модули, YouTube через wb.py. Идемпотентен,
  прогнан 20.11: OK.
- `sunday_app.py` + sunday-app.cmd + ярлык SundayStreams — окно программы:
  статус карточек/ключей, «Подготовить карточки», «Начать трансляцию», «Стоп».

## Шаги

1. [x] Удалить черновик YouTube `oWJdi8YXCxY` (разрешение пользователя, удалён 20.11).
2. [x] VK: получен бессрочный пользовательский токен (implicit flow), проверено:
   video.get работает; video.save(live=1)/startStreaming для сценария не подходят
   (карточка не на сообществе, нет планирования/предпросмотра) → внутренний API.
3. [x] RUTUBE: эндпоинты записаны, rutube_live.py написан, create/get/delete
   проверены на тестовых карточках (созданы и удалены).
4. [x] sunday_setup.py переписан на vk_live/rutube_live; сквозной прогон 20.11 22:57.
5. [x] sunday_app.py (окно программы), ярлык на рабочем столе, статусы зелёные.
6. [x] Автономность: «SundayStreams Prepare» (сб 18:00) и «SundayStreams Go Live
   VK RUTUBE» (вс 10:00) созданы 21.11; утренний запуск OBS — по ярлыку.
7. [x] Скрытая сквозная проверка 20–21.11: предпросмотр VK подтверждён, поток до
   платформ, go-live VK через PUT use_stream_preview_mode=false; вывод: RUTUBE
   стартует от потока (hold-until-planned невозможен) — зафиксировано в RUNBOOK.
8. [x] Обновлены SUNDAY-RUNBOOK.md, SESSION-HANDOFF.md, AGENTS.md.

## Ограничения (из AGENTS.md, сохраняются)

- Профиль OBS «Трансляции» не менять (кроме ключей в obs-multi-rtmp.json при закрытом OBS).
- Только официальные API + разрешённый пользователем внутренний API RUTUBE.
- Без публичных постов/уведомлений; VK доступ по ссылке, YT ограниченный, RUTUBE только по ссылке.
- Не выводить ключи/токены в логи и документацию.
