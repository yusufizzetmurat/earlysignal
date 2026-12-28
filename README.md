# KAP filings explorer

A self-hosted research tool for company filings from [KAP](https://www.kap.org.tr), the Turkish
public disclosure platform. You import filings, and it sorts them by what happened, groups the
ones about the same matter and shows what changed since the last report. The interface is in
Turkish.

It is a reading aid. It gives no investment advice, ratings or price targets.

## What it is for

- **Follow a company.** Each company has a timeline of developments, a status card, its share
  trade notices and its price against the BIST 100.
- **Compare reports.** Financial and activity reports are compared sentence by sentence with the
  previous one.
- **Screen the market.** Ready-made questions such as "which companies announced a buy-back in the
  last 90 days?"
- **Follow a report season.** Who has filed, who has not, and who was given extra time.
- **Look back.** Every API route takes `as_of=YYYY-MM-DD` and answers with only the filings
  published by that day.

Events are found with rules, not a language model. The rules are plain YAML in
[`backend/event_rules`](backend/event_rules).

## Setup

You need Docker.

```sh
docker compose up --build -d
docker compose exec api python -m app.cli demo
```

Open <http://localhost:3000>. The second command loads an invented market of 24 companies, so you
can look around before importing anything. The API documentation is at
<http://localhost:8000/docs>. Ports and other defaults can be changed in `.env`, see
[`.env.example`](.env.example).

To start again with an empty database, run `docker compose down -v`. This deletes everything you
imported.

## Importing your own data

No filings or prices are included. Put your files in `data/`, which git ignores and the API
container sees as `/data`:

```sh
docker compose exec api python -m app.cli import \
  --companies /data/companies.csv --filings /data/filings.jsonl --prices /data/prices.csv
```

Files can be `.csv` with a header line or `.jsonl`. Import the companies first or in the same
command. An import can be repeated: existing rows are updated.

| File | Required | Optional |
| --- | --- | --- |
| companies | `ticker`, `name` | `codes`, `sector`, `member_id` |
| filings | `index` (KAP number), `published_at`, and `company` (filer's title) or `ticker` | `related` (tickers), `kap_class`, `subject`, `summary`, `text` or `html`, `year`, `term`, `is_late` |
| prices | `ticker`, `day`, `close` | `volume`, `adj_close` |

Use the ticker `XU100` for the BIST 100 index. `demo --out FOLDER` writes example files in these
formats.

### Fetching from KAP

One company's filings can also be saved from kap.org.tr and then imported:

```sh
docker compose exec api python -m app.cli fetch TICKER --from 2026-01-01 --to 2026-06-30
docker compose exec api python -m app.cli import --export /data/kap/TICKER
```

This waits at least two seconds between requests. Check KAP's terms before you use it. Sharing or
republishing KAP data may need a licence. On Linux the container writes to `data/` as user 1000.

## Development

You need [uv](https://docs.astral.sh/uv/), Node.js 22 and Docker for the database.

```sh
make demo                      # database, migrations and the demo market
make api                       # http://localhost:8000
cd frontend && npm ci && cd .. && make web   # http://localhost:3000
make check test
cd frontend && npx playwright install chromium && npm run e2e
```

After editing the rules, run `uv run python -m app.cli process` in `backend/`. Semantic drift
between filings is optional: install it with `uv sync --extra ml` and run
`uv run python -m app.cli drift`.

The backend is FastAPI, SQLAlchemy and PostgreSQL with pgvector. The frontend is Next.js.

## Limits

- Rules make mistakes. The original filing on KAP is always the reference, and each page links to it.
- Scanned PDFs are not read.
- There are no accounts. The ports are bound to localhost, so add your own access control before
  exposing them.
