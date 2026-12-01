# -*- coding: utf-8 -*-
"""Скрытая диагностика нативного жизненного цикла трансляций.

Создаёт скрытые тестовые карточки (только по ссылке), подаёт реальный поток
из профиля OBS «Тест автозапуска» и проверяет, что платформы сами:
  1. держат предпросмотр до назначенного времени (без публичного эфира);
  2. начинают публичный эфир ровно в назначенное время;
  3. нативно завершают эфир и сохраняют запись после остановки потока.

Никаких API-переходов в эфир (transition/start/stop) здесь нет. Используются
только тестовый профиль OBS и тестовые ключи; конфиги OBS резервируются и
восстанавливаются в finally. Рабочий permkey RUTUBE не перепривязывается.

Запуск:
  python streamplanner_check.py --template sunday --when "2026-11-29 10:00"

Требования перед запуском: OBS полностью закрыт, сессии VK/RUTUBE живы,
настроен YouTube OAuth. Боевые карточки и рабочий профиль «Трансляции» не
затрагиваются.
"""
import argparse
import copy
import ctypes
import datetime
import json
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import obs_stream

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT, "streamplanner-config.json")

OBS_EXE = r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"
OBS_TEST_PROFILE = "Тест автозапуска"
OBS_DIR = os.path.join(os.environ.get("APPDATA", ""), "obs-studio")
OBS_USER_INI = os.path.join(OBS_DIR, "user.ini")
OBS_SAFE_MODE_MARKER = os.path.join(OBS_DIR, "safe_mode")
OBS_TEST_TARGETS = os.path.join(
    OBS_DIR, "basic", "profiles", OBS_TEST_PROFILE, "obs-multi-rtmp.json")

PLATFORM_ORDER = ("youtube", "vk", "rutube")


# ------------------------------------------------------------------ waits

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
    """Полный цикл проверки. Переходы платформ не вызываются никогда:
    состояние только читается. При любом исходе тестовые карточки удаляются
    и OBS-конфиги восстанавливаются."""
    created = {}

    def read_one(platform, info):
        # чтение состояния устойчиво к временным сетевым сбоям платформ
        last = None
        for _ in range(4):
            try:
                return platform.get_broadcast(info.broadcast_id)
            except Exception as exc:
                last = exc
                time.sleep(5)
        raise RuntimeError("%s: не удалось прочитать состояние — %s"
                           % (platform.name, last))

    def read_states():
        return {name: read_one(platform, created[name])
                for name, platform in platforms.items()}

    def read_before_schedule():
        states = read_states()
        for name, state in states.items():
            if state.live:
                raise RuntimeError(name + ": эфир начался раньше расписания")
            if not state.preview:
                raise RuntimeError(name + ": предпросмотр не работает")
        return states

    def settle_into_preview():
        # платформам нужно несколько секунд, чтобы зарегистрировать поток;
        # «раньше расписания» — немедленный провал, ожидание касается
        # только ещё не поднявшегося предпросмотра
        deadline = time.monotonic() + 180
        while True:
            try:
                return read_before_schedule()
            except RuntimeError as exc:
                if "предпросмотр" not in str(exc) or time.monotonic() >= deadline:
                    raise
                time.sleep(5)

    try:
        for name, platform in platforms.items():
            created[name] = platform.ensure_broadcast(template, when, test=True)
        obs.start_test_stream()
        settle_into_preview()
        remaining = max(0, (when - datetime.datetime.now()).total_seconds())
        # запас в 2 минуты: чтения состояний с сетевыми ретраями могут
        # занимать десятки секунд, дедлайн не должен обгонять предикат
        wait(read_before_schedule,
             lambda states: datetime.datetime.now() >= when, remaining + 120, 10)
        # платформам даётся до 10 минут на нативный переход в эфир
        wait(read_states, lambda states: all(state.live for state in states.values()), 600, 10)
        obs.stop_test_stream()
        for name, platform in platforms.items():
            info = created[name]
            wait(lambda p=platform, i=info: read_one(p, i),
                 lambda state: state.finished, 900, 30)
            wait(lambda p=platform, i=info: read_one(p, i),
                 lambda state: bool(state.recording_url), 3600, 60)
    finally:
        obs.restore_after_test()
        for name, info in created.items():
            platforms[name].delete_broadcast(info.broadcast_id)


# ---------------------------------------------------------- obs test wrap

class ObsTestBroadcast:
    """Тестовое вещание из профиля OBS «Тест автозапуска».

    Конфиги (user.ini, obs-multi-rtmp.json тестового профиля) резервируются
    перед изменением и восстанавливаются в restore_after_test()."""

    def __init__(self, profile=OBS_TEST_PROFILE):
        self.profile = profile
        self._backups = {}
        self._process = None

    # ------------------------------------------------------------- files

    def _backup(self, path):
        if path in self._backups or not os.path.exists(path):
            return
        self._backups[path] = path + ".streamplanner-check-backup"
        shutil.copy2(path, self._backups[path])

    def _set_default_profile(self):
        """obs-multi-rtmp читает конфиг профиля по умолчанию (user.ini) на
        момент загрузки плагина — раньше применения --profile. Перед стартом
        OBS default profile временно переключается на тестовый."""
        import configparser
        self._backup(OBS_USER_INI)
        parser = configparser.ConfigParser(strict=False)
        parser.optionxform = str
        parser.read(OBS_USER_INI, encoding="utf-8-sig")
        if not parser.has_section("Basic"):
            parser.add_section("Basic")
        parser.set("Basic", "Profile", self.profile)
        parser.set("Basic", "ProfileDir", self.profile)
        with open(OBS_USER_INI, "w", encoding="utf-8") as handle:
            parser.write(handle, space_around_delimiters=False)

    def _write_targets(self, targets):
        """targets: {платформа: (rtmp-сервер, ключ)} для VK и RUTUBE.

        Существующие выводы тестового профиля обновляются ПО ИМЕНИ с
        сохранением их id — плагин obs-multi-rtmp корректно стартует только
        выводы с уже известными ему id (проверено 24.11: выводы со свежими
        случайными id не стартуют, а с дублирующимся id делят настройки).
        YouTube сюда не входит: его подаёт штатный вывод профиля, ключ
        которого уже настроен. Ключи в лог не попадают."""
        self._backup(OBS_TEST_TARGETS)
        if not os.path.exists(OBS_TEST_TARGETS):
            raise RuntimeError("нет конфига obs-multi-rtmp тестового профиля: %s"
                               % OBS_TEST_TARGETS)
        config = json.load(open(OBS_TEST_TARGETS, encoding="utf-8-sig"))
        updated = set()
        for target in config.get("targets", []):
            name = (target.get("name") or "").lower()
            for platform, (server, key) in targets.items():
                if platform.lower() in name:
                    target.setdefault("service-param", {})
                    target["service-param"]["server"] = server
                    target["service-param"]["key"] = key
                    target["service-param"]["use_auth"] = False
                    updated.add(platform)
        missing = set(targets) - updated
        if missing:
            raise RuntimeError(
                "в тестовом профиле OBS нет выводов для: %s — добавьте их "
                "вручную в obs-multi-rtmp профиля «%s»" % (
                    ", ".join(sorted(missing)), self.profile))
        with open(OBS_TEST_TARGETS, "w", encoding="utf-8") as handle:
            json.dump(config, handle, ensure_ascii=False, indent=1)

    # ------------------------------------------------------------ process

    @staticmethod
    def _obs_running():
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq obs64.exe"],
            capture_output=True, text=True, timeout=30)
        return "obs64.exe" in (out.stdout or "")

    def configure_targets(self, targets):
        if self._obs_running():
            raise RuntimeError("OBS уже запущен — закройте OBS полностью перед проверкой")
        self._set_default_profile()
        self._write_targets(targets)

    def start_test_stream(self):
        try:
            os.remove(OBS_SAFE_MODE_MARKER)
        except OSError:
            pass
        if not os.path.exists(OBS_EXE):
            raise RuntimeError("не найден OBS: %s" % OBS_EXE)
        self._process = subprocess.Popen(
            [OBS_EXE, "--profile", self.profile, "--minimized"],
            cwd=os.path.dirname(OBS_EXE))
        # OBS принимает websocket-соединение раньше, чем становится готов
        # выполнять запросы — StartStream повторяется до готовности
        deadline = time.monotonic() + 120
        last = None
        while time.monotonic() < deadline:
            ws = self._wait_websocket()
            try:
                obs_stream.request(ws, "StartStream", "check-start")
                return
            except RuntimeError as exc:
                last = exc
                if "not ready" not in str(exc):
                    raise
                time.sleep(3)
            finally:
                try:
                    ws.sock.close()
                except OSError:
                    pass
        raise RuntimeError("OBS не готов к StartStream за 120 с: %s" % last)

    def _wait_websocket(self, timeout=90):
        deadline = time.monotonic() + timeout
        cfg = obs_stream.read_plugin_config()
        last = None
        while time.monotonic() < deadline:
            try:
                return obs_stream.connect_identified(cfg)
            except Exception as exc:
                last = exc
                time.sleep(2)
        raise RuntimeError("obs-websocket не поднялся за %d с: %s" % (timeout, last))

    def stop_test_stream(self):
        if self._obs_running():
            try:
                ws = self._wait_websocket(timeout=30)
                try:
                    obs_stream.request(ws, "StopStream", "check-stop")
                finally:
                    try:
                        ws.sock.close()
                    except OSError:
                        pass
            except Exception as exc:
                print("OBS: не удалось остановить вещание через websocket — %s" % exc)
        self._close_obs()

    def _close_obs(self):
        if not self._obs_running():
            return
        hwnd = ctypes.windll.user32.FindWindowW("OBS Studio", None)
        if hwnd:
            ctypes.windll.user32.SendMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        for _ in range(30):
            if not self._obs_running():
                return
            time.sleep(1)
        subprocess.run(["taskkill", "/F", "/IM", "obs64.exe"],
                       capture_output=True, timeout=30)
        for _ in range(10):
            if not self._obs_running():
                return
            time.sleep(1)
        raise RuntimeError("OBS не закрылся даже после taskkill")

    def restore_after_test(self):
        try:
            self._close_obs()
        finally:
            for path, backup in self._backups.items():
                try:
                    shutil.copy2(backup, path)
                    os.remove(backup)
                except OSError as exc:
                    print("OBS: не удалось восстановить %s — %s (бэкап: %s)"
                          % (path, exc, backup))
            self._backups.clear()


# ------------------------------------------------------------------- cli

def _print_state(name, state):
    print("%s: preview=%s live=%s finished=%s recording=%s" % (
        name, state.preview, state.live, state.finished,
        "да" if state.recording_url else "нет"))


def main():
    # компьютер не должен уснуть во время длительной проверки
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)

    parser = argparse.ArgumentParser(description="Скрытая проверка нативного жизненного цикла")
    parser.add_argument("--template", required=True)
    parser.add_argument("--when", required=True, help='дата/время "YYYY-MM-DD HH:MM"')
    parser.add_argument("--platforms", default="youtube,vk,rutube",
                        help="список площадок через запятую (по умолчанию все)")
    args = parser.parse_args()

    import streamplanner_templates
    from streamplanner_core import create_broadcasts
    from youtube_live import YouTubePlatform
    from vk_live import VKPlatform
    from rutube_live import RutubePlatform

    when = datetime.datetime.strptime(args.when, "%Y-%m-%d %H:%M")
    if when <= datetime.datetime.now():
        raise SystemExit("ОШИБКA: время проверки должно быть в будущем")
    if when > datetime.datetime.now() + datetime.timedelta(days=90):
        raise SystemExit("ОШИБКА: планировать можно не дальше 90 дней вперёд")

    config = streamplanner_templates.load_config()
    template = copy.deepcopy(streamplanner_templates.get_template(config, args.template))
    # нативные флаги включаются только здесь, в копии для скрытой проверки:
    template["youtube"]["auto_start"] = True
    template["youtube"]["auto_stop"] = True
    template["rutube"]["auto_start"] = True

    all_platforms = {
        "youtube": YouTubePlatform(),
        "vk": VKPlatform(),
        "rutube": RutubePlatform(),
    }
    wanted = [p.strip() for p in args.platforms.split(",") if p.strip()]
    unknown = set(wanted) - set(all_platforms)
    if unknown:
        raise SystemExit("неизвестные площадки: " + ", ".join(sorted(unknown)))
    platforms = {name: all_platforms[name] for name in wanted}
    obs = ObsTestBroadcast()
    created = {}
    check_started = False
    try:
        results, errors = create_broadcasts(platforms, template, when, test=True)
        created.update(results)
        for name, err in errors.items():
            print("%s: ОШИБКА создания — %s" % (name, err))
        if errors:
            raise RuntimeError("не все карточки созданы — проверка прервана")

        targets = {}
        if "vk" in results:
            targets["VK"] = platforms["vk"].credentials(results["vk"].broadcast_id)
        if "rutube" in results:
            targets["RUTUBE"] = platforms["rutube"].credentials(results["rutube"].broadcast_id)
        obs.configure_targets(targets)
        print("OBS: тестовый профиль настроен (VK/RUTUBE — выводы плагина, "
              "YouTube — штатный вывод профиля); ключи в лог не попадают")
        check_started = True  # дальше карточки удаляет finally в run_native_check
        run_native_check(platforms, template, when, obs)
        for name, info in created.items():
            _print_state(name, platforms[name].get_broadcast(info.broadcast_id))
        print("ПРОВЕРКА ПРОЙДЕНА: предпросмотр до времени, нативный эфир, "
              "нативное завершение и запись на всех площадках")
        return 0
    finally:
        obs.restore_after_test()
        if not check_started:
            for name, info in created.items():
                try:
                    platforms[name].delete_broadcast(info.broadcast_id)
                    print("%s: тестовая карточка удалена" % name)
                except Exception as exc:
                    print("%s: не удалось удалить тестовую карточку — %s" % (name, exc))


if __name__ == "__main__":
    sys.exit(main())
