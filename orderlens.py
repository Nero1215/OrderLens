"""Import small order feeds atomically and inspect category totals."""
import argparse
import csv
from contextlib import closing
from datetime import date
from decimal import Decimal
import html
import json
from pathlib import Path
import re
import sqlite3
import sys

HEADER = ["order_id", "order_date", "category", "amount"]
SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY NOT NULL,
    order_date TEXT NOT NULL,
    category TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents BETWEEN 0 AND 999999999)
);
CREATE INDEX IF NOT EXISTS orders_category ON orders(category);
"""


def read_orders(path):
    orders = []
    with Path(path).open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source, strict=True)
        if reader.fieldnames != HEADER:
            raise ValueError("Expected header: " + ",".join(HEADER))
        for row_number, row in enumerate(reader, start=2):
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"Record {row_number}: wrong number of fields")
            order_id, day, category, amount = (row[key].strip() for key in HEADER)
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", order_id):
                raise ValueError(f"Record {row_number}: invalid order_id")
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
                raise ValueError(f"Record {row_number}: date must be YYYY-MM-DD")
            try:
                date.fromisoformat(day)
            except ValueError as error:
                raise ValueError(f"Record {row_number}: invalid calendar date") from error
            if not category or len(category) > 60 or any(ord(char) < 32 for char in category):
                raise ValueError(f"Record {row_number}: invalid category")
            if not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,2})?", amount):
                raise ValueError(f"Record {row_number}: amount must be 0 to 9999999.99 with at most two decimals")
            orders.append((order_id, day, category, int(Decimal(amount) * 100)))
    return orders


def import_orders(database, source):
    # Validate the complete file before any database mutation.
    orders = read_orders(source)
    inserted = 0
    duplicates = 0
    with closing(sqlite3.connect(database, timeout=10)) as connection, connection:
        connection.executescript(SCHEMA)
        # Acquire the write lock before checking existing IDs.
        connection.execute("BEGIN IMMEDIATE")
        for order in orders:
            existing = connection.execute(
                "SELECT order_id, order_date, category, amount_cents FROM orders WHERE order_id = ?",
                (order[0],),
            ).fetchone()
            if existing == order:
                duplicates += 1
            elif existing is not None:
                raise ValueError(f"Conflicting order_id: {order[0]}; batch rolled back")
            else:
                connection.execute("INSERT INTO orders VALUES (?, ?, ?, ?)", order)
                inserted += 1
    return {"inserted": inserted, "duplicates": duplicates}


def summary(database, category=None):
    # Read-only mode prevents a typo in the database path from creating an empty file.
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        return connection.execute(
            """
            SELECT category, COUNT(*), SUM(amount_cents)
            FROM orders WHERE (? IS NULL OR category = ?)
            GROUP BY category ORDER BY category COLLATE BINARY
            """,
            (category, category),
        ).fetchall()


def render_report(rows):
    total_count = sum(count for _, count, _ in rows)
    total_cents = sum(cents for _, _, cents in rows)
    cells = "".join(
        f"<tr><td>{html.escape(category)}</td><td>{count}</td><td>{cents // 100:,}.{cents % 100:02d}</td></tr>"
        for category, count, cents in rows
    )
    if not cells:
        cells = '<tr><td colspan="3">No matching orders.</td></tr>'
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>OrderLens summary</title>
<style>
* {{ box-sizing:border-box }} body {{ margin:0;background:#f4f1fa;color:#282134;font:16px system-ui,sans-serif }}
main {{ max-width:900px;margin:48px auto;padding:24px }}
header {{ border-bottom:2px solid #a398be;padding-bottom:24px }}
h1 {{ font-size:2.5rem;margin:8px 0 }} .eyebrow {{ color:#65527e;letter-spacing:.12em;font-size:.8rem }}
.metrics {{ display:flex;flex-wrap:wrap;gap:16px;margin:24px 0 }}
.card {{ background:white;border:1px solid #ddd5e9;padding:20px;border-radius:14px;flex:1;min-width:180px }}
.card strong {{ display:block;font-size:1.8rem;margin-top:8px }}
.table-wrap {{ overflow-x:auto;background:white;border-radius:14px;border:1px solid #ddd5e9 }}
table {{ width:100%;border-collapse:collapse }} th,td {{ padding:16px;text-align:left;border-bottom:1px solid #eee8f3;overflow-wrap:anywhere }}
th {{ background:#eee8f7 }} footer {{ color:#655c70;font-size:.9rem;margin-top:24px }}
@media(max-width:480px) {{ main {{ margin:12px auto;padding:16px }} h1 {{ font-size:2rem }} th,td {{ padding:12px }} }}
</style>
<main><header><div class="eyebrow">ORDERLENS / LOCAL REPORT</div>
<h1>Order summary</h1><p>A snapshot of the selected orders. Amounts are CAD.</p></header>
<section class="metrics" aria-label="Totals">
<div class="card">Orders<strong>{total_count}</strong></div>
<div class="card">Total CAD<strong>{total_cents // 100:,}.{total_cents % 100:02d}</strong></div></section>
<div class="table-wrap"><table><caption>Totals by category</caption>
<thead><tr><th scope="col">Category</th><th scope="col">Orders</th><th scope="col">CAD</th></tr></thead>
<tbody>{cells}</tbody></table></div>
<footer>Local snapshot generated from SQLite. Refresh by generating the report again.</footer></main></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="orders.db")
    commands = parser.add_subparsers(dest="command", required=True)
    importer = commands.add_parser("import")
    importer.add_argument("csv")
    for name in ("summary", "report"):
        command = commands.add_parser(name)
        command.add_argument("--category")
        if name == "report":
            command.add_argument("--output", default="report.html")
    args = parser.parse_args(argv)
    try:
        if args.command == "import":
            print(json.dumps(import_orders(args.db, args.csv)))
        else:
            rows = summary(args.db, args.category)
            if args.command == "summary":
                print(json.dumps([
                    {"category": category, "orders": count, "amount_cents": cents}
                    for category, count, cents in rows
                ], ensure_ascii=False))
            else:
                output = Path(args.output)
                if output.resolve() == Path(args.db).resolve():
                    raise ValueError("Report output must differ from the database path")
                # Exclusive creation prevents accidental replacement of existing files.
                with output.open("x", encoding="utf-8") as target:
                    target.write(render_report(rows))
                print(str(output))
        return 0
    except (ValueError, OSError, sqlite3.Error, csv.Error) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
