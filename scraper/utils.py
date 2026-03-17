"""
Shared helpers: delay, safe text extraction, timestamp, CSV writing.
"""
import asyncio
import csv
import os
import random
import re
from datetime import datetime
from typing import Any, Optional

def timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")

async def random_delay(min_sec: float = 2.0, max_sec: float = 4.0) -> None:
    await asyncio.sleep(random.uniform(min_sec, max_sec))

async def short_delay(min_sec: float = 1.0, max_sec: float = 2.0) -> None:
    await asyncio.sleep(random.uniform(min_sec, max_sec))

def safe_get(value: Any, default=None):
    if value is None:
        return default
    if isinstance(value, str) and not value.strip():
        return default
    return value

def parse_price(text: Optional[str]) -> Optional[float]:
    if not text:
        return None
    cleaned = re.sub(r"[^\d.]", "", text.replace(",", ""))
    try:
        return float(cleaned) if cleaned else None
    except ValueError:
        return None

def parse_int(text: Optional[str]) -> Optional[int]:
    if not text:
        return None
    match = re.search(r"\d+", text.replace(",", ""))
    return int(match.group()) if match else None

def parse_year(text: Optional[str]) -> Optional[int]:
    if not text:
        return None
    match = re.search(r"(19|20)\d{2}", text)
    return int(match.group()) if match else None

def write_csv(rows: list[dict], filepath: str) -> int:
    if not rows:
        return 0
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    fieldnames = list(rows[0].keys())
    with open(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)

def append_error(errors: list, url: str, error: str) -> None:
    errors.append({"url": url, "error": str(error)})
    print(f"  ERROR: {url} — {error}")

def get_browser_context_kwargs() -> dict:
    return {
        "user_agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/121.0.0.0 Safari/537.36"
        ),
        "viewport": {"width": 1280, "height": 900},
        "locale": "en-AU",
        "timezone_id": "Australia/Sydney",
    }
