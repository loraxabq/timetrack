#!/usr/bin/env python3
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = Path.home() / ".timetrack.db"


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            client TEXT NOT NULL,
            project TEXT,
            start_time TEXT NOT NULL,
            end_time TEXT,
            notes TEXT
        )
    """)
    conn.commit()


def fmt_duration(seconds):
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    return f"{h}h {m:02d}m"


def ask(label, default=None, required=False):
    hint = f" [{default}]" if default else (" (required)" if required else " (optional)")
    while True:
        val = input(f"  {label}{hint}: ").strip()
        if val:
            return val
        if default:
            return default
        if not required:
            return ""
        print("  This field is required.")


def parse_time(s):
    for fmt in ("%H:%M", "%Y-%m-%d %H:%M"):
        try:
            t = datetime.strptime(s, fmt)
            if fmt == "%H:%M":
                t = datetime.now().replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
            return t
        except ValueError:
            continue
    raise ValueError("Use HH:MM or YYYY-MM-DD HH:MM")


def ask_time(label):
    while True:
        raw = ask(label, required=True)
        try:
            return parse_time(raw)
        except ValueError as e:
            print(f"  {e}")


def get_active(conn):
    return conn.execute("SELECT * FROM entries WHERE end_time IS NULL").fetchone()


def entry_label(row):
    return row["client"] + (f" / {row['project']}" if row["project"] else "")


def do_start(conn):
    print()
    client = ask("Client", required=True)
    project = ask("Project")

    start = datetime.now().isoformat(timespec="seconds")
    conn.execute(
        "INSERT INTO entries (client, project, start_time) VALUES (?, ?, ?)",
        (client, project or None, start),
    )
    conn.commit()
    label = client + (f" / {project}" if project else "")
    print(f"\n  Started: {label}  [{datetime.now().strftime('%H:%M')}]")


def do_stop(conn):
    active = get_active(conn)
    if not active:
        print("\n  No active session.")
        return

    end = datetime.now()
    elapsed = (end - datetime.fromisoformat(active["start_time"])).total_seconds()
    print(f"\n  Stopping: {entry_label(active)}  ({fmt_duration(elapsed)})")

    notes = ask("What did you work on?")

    conn.execute(
        "UPDATE entries SET end_time=?, notes=? WHERE id=?",
        (end.isoformat(timespec="seconds"), notes or None, active["id"]),
    )
    conn.commit()
    print("  Saved.")


def do_log_past(conn):
    print()
    client = ask("Client", required=True)
    project = ask("Project")
    start = ask_time("Start time (HH:MM)")
    end = ask_time("End time  (HH:MM)")
    if end <= start:
        print("  End must be after start.")
        return
    notes = ask("What did you work on?")

    conn.execute(
        "INSERT INTO entries (client, project, start_time, end_time, notes) VALUES (?, ?, ?, ?, ?)",
        (client, project or None, start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds"), notes or None),
    )
    conn.commit()
    label = client + (f" / {project}" if project else "")
    print(f"\n  Added: {label}  {fmt_duration((end - start).total_seconds())}")


def do_report(conn):
    print()
    period = ask("Period", default="today").lower()
    client_filter = ask("Filter by client")

    conditions = ["end_time IS NOT NULL"]
    params = []

    if period in ("today", "t"):
        conditions.append("date(start_time) = ?")
        params.append(datetime.now().date().isoformat())
    elif period in ("week", "w"):
        monday = datetime.now().date() - timedelta(days=datetime.now().weekday())
        conditions.append("date(start_time) >= ?")
        params.append(monday.isoformat())

    if client_filter:
        conditions.append("client LIKE ?")
        params.append(f"%{client_filter}%")

    rows = conn.execute(
        f"SELECT * FROM entries WHERE {' AND '.join(conditions)} ORDER BY start_time",
        params,
    ).fetchall()

    if not rows:
        print("\n  No entries found.")
        return

    totals = {}
    grand = 0
    for row in rows:
        secs = (
            datetime.fromisoformat(row["end_time"]) - datetime.fromisoformat(row["start_time"])
        ).total_seconds()
        key = (row["client"], row["project"] or "")
        totals[key] = totals.get(key, 0) + secs
        grand += secs

    print(f"\n  Report — {period}\n")
    print(f"  {'Client / Project':<32} {'Hours':>8}")
    print("  " + "-" * 42)
    for (client, project), secs in sorted(totals.items()):
        label = client + (f" / {project}" if project else "")
        print(f"  {label:<32} {secs / 3600:>7.2f}h")
    print("  " + "-" * 42)
    print(f"  {'TOTAL':<32} {grand / 3600:>7.2f}h")


def do_view_log(conn):
    rows = conn.execute(
        "SELECT * FROM entries WHERE end_time IS NOT NULL ORDER BY start_time DESC LIMIT 20"
    ).fetchall()

    if not rows:
        print("\n  No entries yet.")
        return

    print()
    print(f"  {'#':<5} {'Date':<12} {'Client / Project':<28} {'Duration':<10} Notes")
    print("  " + "-" * 82)
    for row in rows:
        start = datetime.fromisoformat(row["start_time"])
        end = datetime.fromisoformat(row["end_time"])
        secs = (end - start).total_seconds()
        print(
            f"  {row['id']:<5} {start.strftime('%Y-%m-%d'):<12} {entry_label(row):<28} "
            f"{fmt_duration(secs):<10} {row['notes'] or ''}"
        )


def do_delete(conn):
    do_view_log(conn)
    print()
    raw = ask("Entry # to delete (Enter to cancel)")
    if not raw:
        return
    try:
        entry_id = int(raw)
    except ValueError:
        print("  Invalid number.")
        return

    row = conn.execute("SELECT * FROM entries WHERE id=?", (entry_id,)).fetchone()
    if not row:
        print(f"  No entry #{entry_id}.")
        return

    confirm = ask(f"Delete '{entry_label(row)}'? (y/N)")
    if confirm.lower() == "y":
        conn.execute("DELETE FROM entries WHERE id=?", (entry_id,))
        conn.commit()
        print("  Deleted.")
    else:
        print("  Cancelled.")


def main():
    conn = get_db()
    init_db(conn)

    while True:
        active = get_active(conn)
        if active:
            elapsed = (datetime.now() - datetime.fromisoformat(active["start_time"])).total_seconds()
            status = f"  (tracking: {entry_label(active)} — {fmt_duration(elapsed)})"
        else:
            status = ""

        print(f"\n=== Time Tracker ==={status}")
        print("  1) Start session")
        if active:
            print("  2) Stop session")
        print("  3) Log past time")
        print("  4) View report")
        print("  5) View recent entries")
        print("  6) Delete an entry")
        print("  q) Quit")

        choice = input("\n> ").strip().lower()
        print()

        if choice == "1":
            if active:
                print(f"  Already tracking {entry_label(active)}. Stop it first.")
            else:
                do_start(conn)
        elif choice == "2":
            do_stop(conn)
        elif choice == "3":
            do_log_past(conn)
        elif choice == "4":
            do_report(conn)
        elif choice == "5":
            do_view_log(conn)
        elif choice == "6":
            do_delete(conn)
        elif choice in ("q", "quit", "exit"):
            break

    conn.close()


if __name__ == "__main__":
    main()
