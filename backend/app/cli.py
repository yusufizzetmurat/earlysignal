"""Import filings and prices into the database.

uv run python -m app.cli --help
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections.abc import Awaitable, Callable
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy.ext.asyncio import AsyncSession

from app import demo
from app.config import get_settings
from app.database import standalone_session
from app.services import importer
from app.services.fetch import fetch_company
from app.services.kap_client import KapClient, KapError
from app.services.pipeline import process, update_drift

Step = Callable[[AsyncSession], Awaitable[object]]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Import KAP filings.")
    commands = parser.add_subparsers(dest="command", required=True)

    load = commands.add_parser("import", help="import .csv or .jsonl files, then process them")
    load.add_argument("--companies", type=Path, metavar="FILE")
    load.add_argument("--filings", type=Path, metavar="FILE", action="append", default=[])
    load.add_argument("--prices", type=Path, metavar="FILE", action="append", default=[])
    load.add_argument(
        "--export", type=Path, metavar="FOLDER", action="append", default=[],
        help="a folder written by the fetch command",
    )  # fmt: skip

    sample = commands.add_parser("demo", help="generate an invented market and import it")
    sample.add_argument("--out", type=Path, metavar="FOLDER", help="keep the generated files")

    fetch = commands.add_parser("fetch", help="save one company's filings from kap.org.tr")
    fetch.add_argument("ticker")
    fetch.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    fetch.add_argument("--to", dest="end", type=date.fromisoformat, required=True)
    fetch.add_argument("--out", type=Path, help="default: data/kap/TICKER")

    commands.add_parser("process", help="repeat the processing step, for example after a rule edit")
    commands.add_parser("drift", help="compute semantic drift (needs the ml extra)")
    return parser


async def _run(*steps: Step) -> None:
    async with standalone_session() as session:
        for step in steps:
            await step(session)
        await session.commit()


def _import_steps(
    companies: Path | None, filings: list[Path], prices: list[Path], exports: list[Path]
) -> list[Step]:
    async def load(session: AsyncSession) -> None:
        if companies:
            rows = importer.read_rows(companies, importer.CompanyRow)
            print(f"{companies}: {await importer.import_companies(session, rows)}")
        for folder in exports:
            print(f"{folder}: {await importer.import_export(session, folder)}")
        for path in filings:
            found = importer.read_rows(path, importer.FilingRow)
            print(f"{path}: {await importer.import_filings(session, found)}")
        for path in prices:
            closes = importer.read_rows(path, importer.PriceRow)
            print(f"{path}: {await importer.import_prices(session, closes)}")

    return [load, _process]


async def _process(session: AsyncSession) -> None:
    await process(session, print)


async def _drift(session: AsyncSession) -> None:
    embedded, events = await update_drift(session)
    print(f"{embedded} filings embedded, {events} drift events written")


def _fetch(args: argparse.Namespace) -> int:
    ticker = args.ticker.upper()
    folder = args.out or get_settings().data_dir / "kap" / ticker
    with KapClient() as kap:
        kap.warm_session()
        stats = fetch_company(kap, ticker, args.start, args.end, folder, report=print)
    print(
        f"{folder}: {stats.filings} filings, {stats.details} downloaded, "
        f"{stats.attachments} attachments"
    )
    for failure in stats.failed:
        print(f"failed: {failure}", file=sys.stderr)
    return 1 if stats.failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    try:
        if args.command == "fetch":
            return _fetch(args)
        if args.command == "import":
            if not (args.companies or args.filings or args.prices or args.export):
                parser.error(
                    "import needs at least one of --companies, --filings, --prices, --export"
                )
            steps = _import_steps(args.companies, args.filings, args.prices, args.export)
        elif args.command == "demo":
            with TemporaryDirectory() as scratch:
                files = demo.write(args.out or Path(scratch))
                asyncio.run(
                    _run(*_import_steps(files.companies, [files.filings], [files.prices], []))
                )
            return 0
        else:
            steps = [_process if args.command == "process" else _drift]
        asyncio.run(_run(*steps))
    except (importer.ImportFailed, KapError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
