#!/usr/bin/env python3
"""
Car subscription pricing scraper — CLI entry point.

Usage:
  python scraper.py --site karmo
  python scraper.py --site carbar
  python scraper.py --site all

Output: timestamped CSVs in ./output/
"""
import argparse
import asyncio
import os
import sys

# Allow running from repo root or scraper/ directory
_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)

from scrapers.karmo import scrape_karmo
from scrapers.carbar import scrape_carbar
from utils import timestamp, write_csv

OUTPUT_DIR = os.path.join(_here, "output")


def _rows_from_karmo(listings) -> list[dict]:
    rows = []
    for lst in listings:
        rows.extend(lst.to_rows())
    return rows


def _rows_from_carbar(listings) -> list[dict]:
    rows = []
    for lst in listings:
        rows.extend(lst.to_rows())
    return rows


async def run_karmo():
    errors: list[dict] = []
    print("=" * 60)
    print("KARMO SCRAPER")
    print("=" * 60)
    listings = await scrape_karmo(errors)
    rows = _rows_from_karmo(listings)

    ts = timestamp()
    karmo_path = os.path.join(OUTPUT_DIR, f"karmo_pricing_{ts}.csv")
    errors_path = os.path.join(OUTPUT_DIR, f"errors_{ts}.csv")

    n = write_csv(rows, karmo_path)
    print(f"\nSaved {n} rows → {karmo_path}")

    n_tiers = n // len(listings) if listings else 0
    print(f"\nKarmo: {len(listings)} vehicles, "
          f"~{n_tiers} tiers each = {n} rows. "
          f"{len(errors)} errors.")

    if errors:
        write_csv(errors, errors_path)
        print(f"Errors → {errors_path}")

    return listings, errors


async def run_carbar():
    errors: list[dict] = []
    print("=" * 60)
    print("CARBAR SCRAPER")
    print("=" * 60)
    listings = await scrape_carbar(errors)
    rows = _rows_from_carbar(listings)

    ts = timestamp()
    carbar_path = os.path.join(OUTPUT_DIR, f"carbar_pricing_{ts}.csv")
    errors_path = os.path.join(OUTPUT_DIR, f"errors_{ts}.csv")

    n = write_csv(rows, carbar_path)
    print(f"\nSaved {n} rows → {carbar_path}")

    n_plans = n // len(listings) if listings else 0
    print(f"\nCarbar: {len(listings)} vehicles, "
          f"~{n_plans} plans each = {n} rows. "
          f"{len(errors)} errors.")

    if errors:
        write_csv(errors, errors_path)
        print(f"Errors → {errors_path}")

    return listings, errors


async def run_all():
    all_errors: list[dict] = []
    ts = timestamp()

    print("=" * 60)
    print("KARMO SCRAPER")
    print("=" * 60)
    karmo_errors: list[dict] = []
    karmo_listings = await scrape_karmo(karmo_errors)
    all_errors.extend(karmo_errors)
    karmo_rows = _rows_from_karmo(karmo_listings)
    karmo_path = os.path.join(OUTPUT_DIR, f"karmo_pricing_{ts}.csv")
    n_karmo = write_csv(karmo_rows, karmo_path)

    print("=" * 60)
    print("CARBAR SCRAPER")
    print("=" * 60)
    carbar_errors: list[dict] = []
    carbar_listings = await scrape_carbar(carbar_errors)
    all_errors.extend(carbar_errors)
    carbar_rows = _rows_from_carbar(carbar_listings)
    carbar_path = os.path.join(OUTPUT_DIR, f"carbar_pricing_{ts}.csv")
    n_carbar = write_csv(carbar_rows, carbar_path)

    errors_path = os.path.join(OUTPUT_DIR, f"errors_{ts}.csv")

    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    karmo_tiers = n_karmo // len(karmo_listings) if karmo_listings else 0
    carbar_plans = n_carbar // len(carbar_listings) if carbar_listings else 0
    print(f"Karmo:  {len(karmo_listings)} vehicles, "
          f"~{karmo_tiers} tiers each = {n_karmo} rows. "
          f"{len(karmo_errors)} errors.")
    print(f"Carbar: {len(carbar_listings)} vehicles, "
          f"~{carbar_plans} plans each = {n_carbar} rows. "
          f"{len(carbar_errors)} errors.")
    print(f"\nOutput files:")
    print(f"  {karmo_path}")
    print(f"  {carbar_path}")

    if all_errors:
        write_csv(all_errors, errors_path)
        print(f"  {errors_path}")


def main():
    parser = argparse.ArgumentParser(
        description="Scrape car subscription pricing from Karmo and Carbar."
    )
    parser.add_argument(
        "--site",
        choices=["karmo", "carbar", "all"],
        required=True,
        help="Which site to scrape.",
    )
    args = parser.parse_args()

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    if args.site == "karmo":
        asyncio.run(run_karmo())
    elif args.site == "carbar":
        asyncio.run(run_carbar())
    else:
        asyncio.run(run_all())


if __name__ == "__main__":
    main()
