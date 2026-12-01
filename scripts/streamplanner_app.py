# -*- coding: utf-8 -*-
"""Окно StreamPlanner: шаблон + дата/время + одна кнопка создания.

Приложение только запускает CLI streamplanner_setup.py create и показывает
понятный итог: что создано, что пошло не так и как это исправить. Сырые
логи пользователю не показываются — они пишутся в logs/ рядом с проектом
(кнопка «Журнал» открывает эту папку). Эфир платформы запускают сами
(VK и RUTUBE — нативно по расписанию, YouTube — разовая задача
планировщика через официальный API); вещание в OBS пользователь начинает
сам. С OBS программа не работает.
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
CONFIG_PATH = os.path.join(ROOT, "streamplanner-config.json")
LOG_DIR = os.path.join(ROOT, "logs")
STATE_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "StreamPlanner", "app-state.json")

# служебные строки сырого вывода, которые пользователю не нужны
_NOISE_PREFIXES = ("Traceback", "  File ", "    ", "KeyboardInterrupt")


def build_create_command(template_id, when):
    return [sys.executable, "streamplanner_setup.py", "create",
            "--template", template_id, "--when", when.strftime("%Y-%m-%d %H:%M")]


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
    template = next(item for item in config["templates"] if item["id"] == selected)
    last = state.get("last_when")
    when = datetime.datetime.fromisoformat(last) if last else None
    # прошедшее сохранённое время не подставляем: по умолчанию — ближайшее
    # будущее время шаблона (для воскресного шаблона — ближайшее воскресенье)
    if when is None or when <= now:
        when = next_sunday(template["common"]["start_time"], base=now.date())
    return {"template_id": selected, "date": when.strftime("%d.%m.%Y"),
            "time": when.strftime("%H:%M")}


def load_config():
    import streamplanner_templates
    return streamplanner_templates.load_config()


def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("StreamPlanner")
        self.resizable(False, False)

        config = load_config()
        state = load_state()
        values = initial_values(config, state)

        row = 0
        ttk.Label(self, text="Шаблон:").grid(row=row, column=0, sticky="w", padx=8, pady=4)
        self.template_var = tk.StringVar(value=values["template_id"])
        names = ["%s (%s)" % (t["name"], t["id"]) for t in config["templates"]]
        self.template_box = ttk.Combobox(self, values=names, state="readonly", width=32)
        current = next(i for i, t in enumerate(config["templates"])
                       if t["id"] == values["template_id"])
        self.template_box.current(current)
        self.template_box.grid(row=row, column=1, sticky="we", padx=8, pady=4)
        self._templates = config["templates"]
        row += 1

        ttk.Label(self, text="Дата:").grid(row=row, column=0, sticky="w", padx=8, pady=4)
        self.date_var = tk.StringVar(value=values["date"])
        ttk.Entry(self, textvariable=self.date_var, width=14).grid(
            row=row, column=1, sticky="w", padx=8, pady=4)
        row += 1

        ttk.Label(self, text="Время:").grid(row=row, column=0, sticky="w", padx=8, pady=4)
        self.time_var = tk.StringVar(value=values["time"])
        ttk.Entry(self, textvariable=self.time_var, width=14).grid(
            row=row, column=1, sticky="w", padx=8, pady=4)
        row += 1

        self.create_btn = ttk.Button(self, text="Создать трансляции", command=self.run_create)
        self.create_btn.grid(row=row, column=0, pady=6)
        ttk.Button(self, text="Журнал", command=self.open_logs,
                   width=10).grid(row=row, column=1, sticky="e", padx=8, pady=6)
        row += 1

        self.log_text = tk.Text(self, width=64, height=14, state="disabled")
        self.log_text.grid(row=row, column=0, columnspan=2, padx=8, pady=4)

    # ------------------------------------------------------------------ ui

    def open_logs(self):
        os.makedirs(LOG_DIR, exist_ok=True)
        os.startfile(LOG_DIR)

    def log(self, text):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def selected_template_id(self):
        index = self.template_box.current()
        return self._templates[index]["id"] if index is not None else self.template_var.get()

    def chosen_when(self):
        day = datetime.datetime.strptime(self.date_var.get().strip(), "%d.%m.%Y")
        hour, minute = (int(x) for x in self.time_var.get().strip().split(":"))
        return datetime.datetime.combine(day.date(), datetime.time(hour, minute))

    # ------------------------------------------------------------- actions

    def run_create(self):
        try:
            template_id = self.selected_template_id()
            when = self.chosen_when()
        except ValueError:
            self.log("Ошибка: проверьте формат даты (ДД.ММ.ГГГГ) и времени (ЧЧ:ММ)")
            return
        if when <= datetime.datetime.now():
            self.log("Ошибка: время должно быть в будущем")
            return
        command = build_create_command(template_id, when)
        self.create_btn.configure(state="disabled")
        self.log("Создание карточек: шаблон «%s», %s..."
                 % (template_id, when.strftime("%d.%m.%Y %H:%M")))
        threading.Thread(target=self._run_worker, args=(command,), daemon=True).start()

    def _run_worker(self, command):
        def worker():
            try:
                out = subprocess.run(
                    command, cwd=SCRIPTS_DIR, capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=600)
                text = (out.stdout or "") + (out.stderr or "")
                for line in text.splitlines():
                    if line.startswith(_NOISE_PREFIXES):
                        continue
                    self.after_idle(self.log, line)
                if out.returncode == 0:
                    self.after_idle(self.log,
                                    "Готово. В день эфира запустите вещание "
                                    "в OBS — платформы выйдут в эфир сами.")
                else:
                    self.after_idle(self.log,
                                    "Завершено с ошибками. Прочтите сообщения "
                                    "выше; подробности — в журнале (кнопка "
                                    "«Журнал»). Повторный запуск дубликаты "
                                    "не создаёт.")
            except Exception as exc:
                self.after_idle(self.log, "Ошибка запуска: %s" % exc)
            finally:
                self.after_idle(self.create_btn.configure, {"state": "normal"})

        worker()


def main():
    app = App()
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
