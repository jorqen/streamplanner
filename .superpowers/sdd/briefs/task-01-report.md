# Отчёт по Task 1: Модель нескольких шаблонов

**Статус:** DONE

## Что сделано

Реализована модель нескольких шаблонов трансляций по схеме TDD (шаги 1–4 плана).

1. **Step 1 — тесты:** создан `tests/test_templates.py` с 4 тестами (миграция
   legacy-конфига, независимость двух шаблонов, конфликт общих полей в
   `merge_export`, разделение платформенных полей). В начало файла добавлен
   стандартный для проекта заголовок с добавлением `scripts/` в `sys.path`
   (по образцу `tests/test_core.py`).
2. **Step 2 — красный прогон:** `python -m unittest tests.test_templates -v` →
   `ModuleNotFoundError: No module named 'streamplanner_templates'` (как ожидалось).
3. **Step 3 — реализация:** создан `scripts/streamplanner_templates.py`
   (код дословно из брифа): `load_config_from_dict`, `load_config`,
   `get_template`, `validate_config`, `merge_export`, `_legacy_template`.
   Модуль читает и старый формат конфига (миграция в version 2, шаблон `sunday`),
   и новый (секция `templates` валидируется как есть).
4. **Step 4 — зелёный прогон:** все 4 теста проходят.

## Файлы

- Создан: `scripts/streamplanner_templates.py`
- Создан: `tests/test_templates.py`
- Изменён: `.superpowers/sdd/briefs/task-01-report.md` (этот отчёт)
- `streamplanner-config.json` **не изменялся** (остался в формате версии 1;
  миграция файла — отдельная последующая задача)

## Вывод тестов

- `python -m unittest tests.test_templates -v` → `Ran 4 tests ... OK`
- Полный прогон `python -m unittest discover -s tests` → `Ran 78 tests ... OK`
  (74 существующих + 4 новых, регрессий нет)

## Замечания

- Секреты, сеть и OBS в задаче не использовались; git не инициализировался.
- В `load_config_from_dict` миграция мутирует переданный dict только для
  legacy-формата (создаётся новая обёртка); для нового формата входной dict
  возвращается после валидации — это поведение из брифа, изменений не требуется.
