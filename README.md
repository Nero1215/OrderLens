# OrderLens

A small Python/SQLite order-feed importer with category totals and a standalone HTML report. The sample orders are fictional and all amounts are CAD.

## Run

Python 3.12 or newer. Standard library only. Run from this directory.

```sh
python orderlens.py --db orders.db import samples/orders.csv
python orderlens.py --db orders.db import samples/orders.csv
python orderlens.py --db orders.db summary
python orderlens.py --db orders.db summary --category Books
python orderlens.py --db orders.db report --output report-demo.html
python -m unittest discover -s tests -v
```

Open report-demo.html in a browser. The first import inserts four orders. The second skips four exact duplicates. The overall total is CAD 40.60, of which Books is CAD 28.00. Reports are static snapshots. Choose a new output filename to regenerate one.

## Feed contract

Exact header order is `order_id,order_date,category,amount`. UTF-8 BOM is supported. Leading/trailing spaces are trimmed. IDs are case-sensitive ASCII letters, digits, underscores or hyphens (1–40 characters). Dates must be real YYYY-MM-DD calendar dates. Categories are case-sensitive, 1–60 characters, without control characters. Amounts are nonnegative plain decimals from 0 to 9999999.99 with at most two decimal places. Blank lines are ignored by the CSV reader. A header-only feed is valid.

The importer validates the entire file before connecting to SQLite. Amounts are converted using Decimal into integer cents. Each batch uses a single write transaction. Repeated IDs with identical normalized values are skipped. A changed value for an existing ID rejects the entire batch. This is insert-only ingestion. Correcting existing orders requires a separately designed workflow.

## Design and limits

- `orderlens.py` owns CSV validation, transactional ingestion, SQL aggregation and CLI/report rendering.
- `tests/test_orderlens.py` exercises real temporary SQLite databases, conflicts, file protection and report escaping.
- The database primary key and write lock keep concurrent importers from checking and inserting the same ID independently.
- Reports escape category text. Output creation refuses to overwrite existing files.
- Exit 0 means success, 1 means an operational/input error, and argparse uses exit 2 for invalid CLI arguments.
- Suitable for small local feeds loaded into memory. There is no authentication, service API, cloud deployment, streaming ingestion, tax/currency conversion, or production operations claim. The demo uses exact cents without inventing throughput benchmarks.

## Project scope

This is an AI-assisted portfolio project for local use with sample data.
