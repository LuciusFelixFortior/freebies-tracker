#!/usr/bin/env python3
"""Track freebies/deals in a CSV and list the ones expiring soon.

Usage:
    python3 main.py add "Epic free game" 2026-12-25 "https://store.epicgames.com"
    python3 main.py list
    python3 main.py soon --days 3
"""
import argparse
import csv
import os
from datetime import date, timedelta

FILE = os.path.join(os.path.dirname(__file__), "freebies.csv")
FIELDS = ["name", "expires", "url", "note"]


def load():
    if not os.path.exists(FILE):
        return []
    with open(FILE, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def save(rows):
    with open(FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add")
    p_add.add_argument("name")
    p_add.add_argument("expires", help="Expiry date YYYY-MM-DD")
    p_add.add_argument("url")
    p_add.add_argument("--note", default="")

    sub.add_parser("list")

    p_soon = sub.add_parser("soon")
    p_soon.add_argument("--days", type=int, default=3)

    args = parser.parse_args()
    rows = load()

    if args.cmd == "add":
        if any(r["name"] == args.name and r["url"] == args.url for r in rows):
            print("Already tracked, skipped (dedupe).")
            return
        rows.append({"name": args.name, "expires": args.expires,
                     "url": args.url, "note": args.note})
        save(rows)
        print(f"Added: {args.name} (expires {args.expires})")
    elif args.cmd == "list":
        for r in sorted(rows, key=lambda r: r["expires"]):
            print(f"{r['expires']}  {r['name']}  {r['url']}")
    elif args.cmd == "soon":
        limit = date.today() + timedelta(days=args.days)
        for r in sorted(rows, key=lambda r: r["expires"]):
            if date.today() <= date.fromisoformat(r["expires"]) <= limit:
                print(f"EXPIRING {r['expires']}  {r['name']}  {r['url']}")


if __name__ == "__main__":
    main()
