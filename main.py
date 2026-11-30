import json
import os
import logging
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

URL = "https://raw.githubusercontent.com/Baskerville42/outage-data-ua/refs/heads/main/data/odesa.json"
GROUP = "GPV4.1"
GROUP_NAME = "4.1"

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
STATE_FILE = Path(os.getenv("STATE_FILE", "state.json"))

TZ = ZoneInfo("Europe/Kyiv")
DAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("outage-bot")


def fetch_schedule() -> dict:
    """Возвращает {timestamp_дня: {час: статус}} только для группы 4.1."""
    r = requests.get(URL, timeout=20, headers={"Cache-Control": "no-cache"})
    r.raise_for_status()
    data = r.json()["fact"]["data"]
    return {ts: groups[GROUP] for ts, groups in data.items() if GROUP in groups}


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return None


def save_state(state: dict):
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def has_changes(old: dict, new: dict) -> bool:
    # Изменение = новый день или изменившееся расписание существующего дня.
    # Исчезновение старого дня изменением не считается.
    return any(old.get(ts) != day for ts, day in new.items())


def outage_intervals(day: dict) -> list[tuple[int, int]]:
    """Интервалы отключений в минутах от начала суток (с шагом 30 минут)."""
    slots = []
    for h in range(1, 25):
        st = day.get(str(h), "yes")
        slots.append(st in ("no", "first"))   # первые 30 минут часа
        slots.append(st in ("no", "second"))  # вторые 30 минут часа

    result, start = [], None
    for i, off in enumerate(slots + [False]):
        if off and start is None:
            start = i
        elif not off and start is not None:
            result.append((start * 30, i * 30))
            start = None
    return result


def fmt(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def build_message(schedule: dict, changed: set) -> str:
    lines = [f"⚡ <b>Обновление графика, черга {GROUP_NAME}</b>"]
    for ts in sorted(schedule, key=int):
        dt = datetime.fromtimestamp(int(ts), TZ)
        mark = " 🆕" if ts in changed else ""
        lines.append(f"\n<b>{dt:%d.%m} ({DAYS[dt.weekday()]})</b>{mark}")
        intervals = outage_intervals(schedule[ts])
        if not intervals:
            lines.append("🟢 Отключений нет")
        else:
            for a, b in intervals:
                lines.append(f"🔴 {fmt(a)} – {fmt(b)}")
    return "\n".join(lines)


def send_telegram(text: str):
    r = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        json={"chat_id": CHAT_ID, "text": text, "parse_mode": "HTML"},
        timeout=20,
    )
    r.raise_for_status()


def check_once():
    new = fetch_schedule()
    old = load_state()

    if old is None:
        save_state(new)
        log.info("Первый запуск: состояние сохранено, уведомление не отправляется")
        return

    if has_changes(old, new):
        changed = {ts for ts, day in new.items() if old.get(ts) != day}
        send_telegram(build_message(new, changed))
        log.info("Изменения по %s отправлены", GROUP_NAME)

    # Сохраняем всегда: если менялись только другие группы,
    # состояние 4.1 остаётся прежним, и ничего не отправляется.
    if new != old:
        save_state(new)


def main():
    log.info("Бот запущен, интервал проверки %s сек", CHECK_INTERVAL)
    while True:
        try:
            check_once()
        except Exception:
            log.exception("Ошибка при проверке")
        time.sleep(CHECK_INTERVAL)


def main():
    check_once()


if __name__ == "__main__":
    main()