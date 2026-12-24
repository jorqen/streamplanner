# -*- coding: utf-8 -*-
"""Окно StreamPlanner: шаблон + дата/время + кнопка «Создать трансляции».

Показывает живой статус создания карточек, сверки ключей OBS и задачи
автозапуска. Сырой вывод пишется в logs/ (кнопка «Журнал»).
"""
import datetime
import json
import os
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(ROOT, "scripts")
LOG_DIR = os.path.join(ROOT, "logs")
LOG_PATH = os.path.join(LOG_DIR, "streamplanner-setup.log")
STATE_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "StreamPlanner", "app-state.json")
STATUS_PREFIX = "@@STATUS@@ "

ROW_ORDER = ("youtube", "vk", "rutube", "obs", "task")
ROW_TITLES = {
    "youtube": "YouTube",
    "vk": "VK Video",
    "rutube": "RUTUBE",
    "obs": "OBS — статус",
    "task": "Автозапуск эфира",
}
COLOR_PENDING = "#666666"
COLOR_BUSY = "#005a9e"
COLOR_OK = "#1a7f37"
COLOR_ERROR = "#c00000"


def build_create_command(template_id, when):
    return [sys.executable, "streamplanner_setup.py", "create",
            "--template", template_id, "--when", when.strftime("%Y-%m-%d %H:%M")]


def parse_status_line(line):
    if not line.startswith(STATUS_PREFIX):
        return None
    try:
        event = json.loads(line[len(STATUS_PREFIX):])
    except ValueError:
        return None
    return event if isinstance(event, dict) else None


def status_presentation(event):
    step = event.get("step")
    if step == "finish":
        ok = bool(event.get("ok"))
        return None, event.get("message", ""), COLOR_OK if ok else COLOR_ERROR
    if step == "platform":
        key = event.get("platform", "")
        state = event.get("state")
        if state == "start":
            return key, "создание…", COLOR_BUSY
        if state == "done":
            return key, ("готово — карточка создана" if event.get("created")
                         else "готово — карточка уже была"), COLOR_OK
        return key, event.get("message", "ошибка"), COLOR_ERROR
    if step in ("obs", "task"):
        state = event.get("state")
        if state == "start":
            return step, "настройка…", COLOR_BUSY
        if state == "done":
            return step, "готово — " + event.get("message", ""), COLOR_OK
        return step, event.get("message", "ошибка"), COLOR_ERROR
    return None, "", COLOR_PENDING


def next_sunday(hhmm, base=None):
    hour, minute = (int(x) for x in hhmm.split(":"))
    today = base or datetime.date.today()
    days = (6 - today.weekday()) % 7
    if days == 0 and datetime.datetime.now().time() >= datetime.time(hour, minute):
        days = 7
    return datetime.datetime.combine(
        today + datetime.timedelta(days=days), datetime.time(hour, minute))


def initial_values(config, state, now=None):
    now = now or datetime.datetime.now()
    selected = state.get("last_template", config["templates"][0]["id"])
    template = next((item for item in config["templates"] if item["id"] == selected),
                    config["templates"][0])
    selected = template["id"]
    last = state.get("last_when")
    when = datetime.datetime.fromisoformat(last) if last else None
    if when is None or when <= now:
        when = next_sunday(template["common"]["start_time"], base=now.date())
    return {"template_id": selected, "date": when.strftime("%d.%m.%Y"),
            "time": when.strftime("%H:%M")}


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("StreamPlanner")
        self.resizable(False, False)

        import streamplanner_templates
        config = streamplanner_templates.load_config()
        try:
            with open(STATE_PATH, encoding="utf-8") as handle:
                state = json.load(handle)
        except (OSError, ValueError):
            state = {}
        values = initial_values(config, state)

        ttk.Label(self, text="Шаблон:").grid(row=0, column=0, sticky="w", padx=8, pady=4)
        self.template_var = tk.StringVar(value=values["template_id"])
        self._templates = config["templates"]
        names = ["%s (%s)" % (t["name"], t["id"]) for t in self._templates]
        self.template_box = ttk.Combobox(self, values=names, state="readonly", width=32)
        self.template_box.current(next(i for i, t in enumerate(self._templates)
                                       if t["id"] == values["template_id"]))
        self.template_box.grid(row=0, column=1, sticky="we", padx=8, pady=4)

        ttk.Label(self, text="Дата:").grid(row=1, column=0, sticky="w", padx=8, pady=4)
        self.date_var = tk.StringVar(value=values["date"])
        ttk.Entry(self, textvariable=self.date_var, width=14).grid(
            row=1, column=1, sticky="w", padx=8, pady=4)

        ttk.Label(self, text="Время:").grid(row=2, column=0, sticky="w", padx=8, pady=4)
        self.time_var = tk.StringVar(value=values["time"])
        ttk.Entry(self, textvariable=self.time_var, width=14).grid(
            row=2, column=1, sticky="w", padx=8, pady=4)

        buttons = ttk.Frame(self)
        buttons.grid(row=3, column=0, columnspan=2, pady=6)
        self.create_btn = ttk.Button(buttons, text="Создать трансляции",
                                     command=self.run_create)
        self.create_btn.pack(side="left", padx=4)
        ttk.Button(buttons, text="Журнал", command=self.open_logs,
                   width=10).pack(side="left", padx=4)

        panel = ttk.Frame(self)
        panel.grid(row=4, column=0, columnspan=2, sticky="we", padx=8, pady=4)
        self._rows = {}
        for index, key in enumerate(ROW_ORDER):
            ttk.Label(panel, text=ROW_TITLES[key] + ":").grid(
                row=index, column=0, sticky="nw", pady=2)
            label = ttk.Label(panel, text="—", foreground=COLOR_PENDING,
                              wraplength=340, justify="left")
            label.grid(row=index, column=1, sticky="w", padx=(8, 0), pady=2)
            self._rows[key] = label

        self.summary = ttk.Label(self, text="", wraplength=420, justify="left")
        self.summary.grid(row=5, column=0, columnspan=2, sticky="we", padx=8, pady=(2, 8))

    def open_logs(self):
        os.makedirs(LOG_DIR, exist_ok=True)
        os.startfile(LOG_DIR)

    def set_row(self, key, text, color):
        label = self._rows.get(key)
        if label is not None:
            label.configure(text=text, foreground=color)

    def set_summary(self, text, color=COLOR_PENDING):
        self.summary.configure(text=text, foreground=color)

    def reset_status(self):
        for key in ROW_ORDER:
            self.set_row(key, "—", COLOR_PENDING)
        self.set_summary("")

    def apply_status(self, event):
        key, text, color = status_presentation(event)
        if key is None:
            self.set_summary(text, color)
        else:
            self.set_row(key, text, color)

    def chosen_when(self):
        day = datetime.datetime.strptime(self.date_var.get().strip(), "%d.%m.%Y")
        hour, minute = (int(x) for x in self.time_var.get().strip().split(":"))
        return datetime.datetime.combine(day.date(), datetime.time(hour, minute))

    def run_create(self):
        try:
            when = self.chosen_when()
        except ValueError:
            self.set_summary("Проверьте формат даты (ДД.ММ.ГГГГ) и времени (ЧЧ:ММ)",
                             COLOR_ERROR)
            return
        if when <= datetime.datetime.now():
            self.set_summary("Время должно быть в будущем", COLOR_ERROR)
            return
        template_id = self._templates[self.template_box.current()]["id"]
        command = build_create_command(template_id, when)
        self.create_btn.configure(state="disabled")
        self.reset_status()
        self.set_summary("Создание карточек: шаблон «%s», %s…"
                         % (template_id, when.strftime("%d.%m.%Y %H:%M")))
        threading.Thread(target=self._run_worker, args=(command,), daemon=True).start()

    def _run_worker(self, command):
        raw_tail = []
        finished = False
        code = 1
        try:
            env = dict(os.environ, STREAMPLANNER_STATUS="1", PYTHONIOENCODING="utf-8")
            process = subprocess.Popen(
                command, cwd=SCRIPTS_DIR, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                errors="replace", env=env)
            for line in process.stdout:
                event = parse_status_line(line.rstrip("\n"))
                if event is None:
                    raw_tail.append(line.rstrip("\n"))
                    continue
                if event.get("step") == "finish":
                    finished = True
                self.after_idle(self.apply_status, event)
            code = process.wait(timeout=30)
        except Exception as exc:
            self.after_idle(self.set_summary, "Ошибка запуска: %s" % exc, COLOR_ERROR)
        finally:
            if code != 0 and not finished and raw_tail:
                self._log_raw_tail(raw_tail)
                self.after_idle(
                    self.set_summary,
                    "Завершено с ошибками. Подробности — в журнале (кнопка «Журнал»).",
                    COLOR_ERROR)
            self.after_idle(self.create_btn.configure, {"state": "normal"})

    @staticmethod
    def _log_raw_tail(lines):
        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write("%s — необработанный вывод создания —\n" % stamp)
                for line in lines[-30:]:
                    fh.write("%s %s\n" % (stamp, line))
        except OSError:
            pass


def main():
    app = App()
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
