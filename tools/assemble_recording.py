# -*- coding: utf-8 -*-
"""Локальная склейка сегментов записи OBS без перекодирования (ffmpeg concat + -c copy).

Использование:
  python tools/assemble_recording.py --since "2026-12-20 10:00" --output "C:/Users/Админ/Videos/service-2026-12-20.mkv"
  python tools/assemble_recording.py --include-active --output "C:/Users/Админ/Videos/draft.mkv"
"""
import argparse
import datetime as dt
import os
import subprocess
import sys
import tempfile
import time

import imageio_ffmpeg

VIDEOS_DIR = os.path.join(os.path.expanduser("~"), "Videos")


def find_segments(videos_dir, since=None, include_active=False, now=None, exclude=None):
    now = time.time() if now is None else now
    excluded = os.path.abspath(exclude) if exclude else None
    files = []
    for name in os.listdir(videos_dir):
        if not name.lower().endswith((".mkv", ".mp4")):
            continue
        path = os.path.join(videos_dir, name)
        if excluded and os.path.abspath(path) == excluded:
            continue
        mtime = os.path.getmtime(path)
        if since and mtime < since:
            continue
        if not include_active and now - mtime < 30:
            continue
        files.append((mtime, path))
    files.sort()
    return [path for _, path in files]


def concat_segments(ffmpeg, segments, output, overwrite=False):
    output = os.path.abspath(output)
    if os.path.exists(output) and not overwrite:
        raise FileExistsError("Выходной файл уже существует (используйте --overwrite): %s" % output)
    os.makedirs(os.path.dirname(output), exist_ok=True)
    suffix = ".mp4" if output.lower().endswith(".mp4") else ".mkv"
    with tempfile.NamedTemporaryFile("w", suffix=".txt", encoding="utf-8", delete=False) as fh:
        list_path = fh.name
        for seg in segments:
            escaped = os.path.abspath(seg).replace("'", "'\\''")
            fh.write("file '%s'\n" % escaped)
    cmd = [ffmpeg, "-hide_banner", "-y", "-f", "concat", "-safe", "0",
           "-i", list_path, "-map", "0:v", "-map", "0:a?", "-c", "copy"]
    if suffix == ".mp4":
        cmd += ["-movflags", "+faststart"]
    cmd.append(output)
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    finally:
        os.unlink(list_path)
    if result.returncode != 0:
        raise RuntimeError("ffmpeg завершился с ошибкой:\n" + result.stderr[-3000:])
    return output


def main():
    parser = argparse.ArgumentParser(description="Склейка локальных сегментов записи OBS")
    parser.add_argument("--since", help='Взять сегменты не старше "YYYY-MM-DD HH:MM"')
    parser.add_argument("--videos-dir", default=VIDEOS_DIR)
    parser.add_argument("--output", required=True, help="Итоговый файл (.mkv или .mp4)")
    parser.add_argument("--include-active", action="store_true",
                        help="Включить файлы, изменённые в последние 30 секунд (идущая запись)")
    parser.add_argument("--overwrite", action="store_true", help="Перезаписать итоговый файл")
    parser.add_argument("--dry-run", action="store_true", help="Только показать список сегментов")
    args = parser.parse_args()

    since = None
    if args.since:
        since = dt.datetime.strptime(args.since, "%Y-%m-%d %H:%M").timestamp()

    segments = find_segments(args.videos_dir, since=since,
                             include_active=args.include_active, exclude=args.output)
    if not segments:
        print("Сегменты для склейки не найдены.", file=sys.stderr)
        return 1

    for seg in segments:
        print("%s  (%d МБ)" % (seg, os.path.getsize(seg) // (1024 * 1024)))
    if args.dry_run:
        return 0

    output = concat_segments(imageio_ffmpeg.get_ffmpeg_exe(), segments, args.output,
                             overwrite=args.overwrite)
    print("Готово: %s (%d МБ)" % (output, os.path.getsize(output) // (1024 * 1024)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
