"""
Karmo scraper — karmo.co/subscription-cars
...
"""
import asyncio
import json
import re
from typing import Optional
from urllib.parse import urljoin, urlparse

from playwright.async_api import Page, async_playwright

from models import KarmoListing, KarmoTier
from utils import (
    append_error,
    get_browser_context_kwargs,
    parse_int,
    parse_price,
    parse_year,
    random_delay,
    safe_get,
    short_delay,
    timestamp,
)

LISTING_URL = "https://karmo.co/subscription-cars"
BASE_URL = "https://karmo.co"

API_HINTS = (
    "vehicle", "car", "listing", "search", "inventory",
    "subscription", "plan", "price", "offer", "product",
)


async def _intercept_requests(page: Page, captured: list) -> None:
    async def on_response(response):
        if response.status != 200:
            return
        content_type = response.headers.get("content-type", "")
        if "json" not in content_type:
            return
        url = response.url
        parsed = urlparse(url)
        if not any(h in url.lower() for h in API_HINTS):
            return
        try:
            body = await response.json()
            captured.append({"url": url, "path": parsed.path, "body": body})
        except Exception:
            pass

    page.on("response", on_response)


async def _investigate_apis(page: Page) -> list[dict]:
    captured: list[dict] = []
    await _intercept_requests(page, captured)

    print("  [investigate] Loading listing page...")
    await page.goto(LISTING_URL, timeout=30000, wait_until="domcontentloaded")

    await _try_set_sydney(page)

    await page.wait_for_timeout(5000)
    await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    await page.wait_for_timeout(2000)
    await page.evaluate("window.scrollTo(0, 0)")
    await page.wait_for_timeout(1000)

    return captured


async def _try_set_sydney(page: Page) -> None:
    try:
        loc_selectors = [
            "button[aria-label*='location']",
            "button[aria-label*='Location']",
            "[data-testid*='location']",
            "select[name*='location']",
            "input[placeholder*='suburb']",
            "input[placeholder*='city']",
        ]
        for sel in loc_selectors:
            el = await page.query_selector(sel)
            if el:
                await el.click()
                await page.wait_for_timeout(500)
                sydney_options = await page.query_selector_all(
                    "li:has-text('Sydney'), option:has-text('Sydney'), "
                    "[role='option']:has-text('Sydney')"
                )
                if sydney_options:
                    await sydney_options[0].click()
                    await page.wait_for_timeout(1000)
                    print("  [location] Set to Sydney")
                    return
                tag = await el.evaluate("el => el.tagName.toLowerCase()")
                if tag == "input":
                    await el.fill("Sydney")
                    await page.wait_for_timeout(800)
                    sydney_opt = await page.query_selector(
                        "li:has-text('Sydney'), [role='option']:has-text('Sydney')"
                    )
                    if sydney_opt:
                        await sydney_opt.click()
                        await page.wait_for_timeout(1000)
                        print("  [location] Typed and selected Sydney")
                        return
    except Exception as e:
        print(f"  [location] Could not set Sydney location: {e}")


async def _scrape_via_api(api_calls: list[dict]) -> Optional[list[KarmoListing]]:
    for call in api_calls:
        body = call.get("body")
        if not isinstance(body, dict):
            continue
        for key in ("data", "vehicles", "cars", "results", "items", "listings"):
            candidates = body.get(key)
            if isinstance(candidates, list) and len(candidates) > 0:
                sample = candidates[0]
                if isinstance(sample, dict):
                    print(f"  [api] Found listings API: {call['url']}")
                    print(f"        Top-level key '{key}', "
                          f"{len(candidates)} records, sample keys: "
                          f"{list(sample.keys())[:10]}")
                    listings = _map_api_listings(candidates, call["url"])
                    if listings:
                        return listings
    return None


def _map_api_listings(items: list[dict], source_url: str) -> list[KarmoListing]:
    listings = []
    ts = timestamp()
    for item in items:
        make = (item.get("make") or item.get("brand") or
                item.get("manufacturer") or "")
        model = (item.get("model") or item.get("modelName") or "")
        year = parse_year(str(item.get("year") or item.get("modelYear") or ""))
        slug = (item.get("slug") or item.get("url") or item.get("path") or "")
        url = urljoin(BASE_URL, slug) if slug and not slug.startswith("http") else slug
        avail = (item.get("availability") or item.get("status") or
                 item.get("available") or "")
        tiers = _extract_api_tiers(item)

        listings.append(KarmoListing(
            scraped_at=ts,
            make=safe_get(make),
            model=safe_get(model),
            year=year,
            detail_page_url=safe_get(url),
            availability=safe_get(str(avail)) if avail else None,
            tiers=tiers,
        ))
    return listings


def _extract_api_tiers(item: dict) -> list[KarmoTier]:
    tiers = []
    tier_data = (item.get("plans") or item.get("tiers") or
                 item.get("subscriptionPlans") or item.get("pricing") or [])
    if not isinstance(tier_data, list):
        return tiers
    for t in tier_data:
        if not isinstance(t, dict):
            continue
        tiers.append(KarmoTier(
            plan_name=(t.get("name") or t.get("planName") or
                       t.get("label") or t.get("title")),
            weekly_price=parse_price(
                str(t.get("weeklyPrice") or t.get("price") or t.get("weekly") or "")
            ),
            min_term_months=parse_int(
                str(t.get("minTerm") or t.get("term") or t.get("minTermMonths") or "")
            ),
            weekly_km_included=parse_int(
                str(t.get("weeklyKm") or t.get("kmPerWeek") or
                    t.get("includedKm") or "")
            ),
            excess_km_rate=parse_price(
                str(t.get("excessKmRate") or t.get("excessRate") or
                    t.get("perKm") or "")
            ),
        ))
    return tiers


async def _scrape_listing_page_dom(page: Page) -> list[dict]:
    vehicles = []

    card_selectors = [
        "[data-testid='vehicle-card']",
        "[class*='VehicleCard']",
        "[class*='vehicle-card']",
        "[class*='CarCard']",
        "[class*='car-card']",
        "article[class*='card']",
        "a[href*='/subscription-cars/']",
    ]
    card_sel = None
    for sel in card_selectors:
        try:
            await page.wait_for_selector(sel, timeout=8000)
            count = len(await page.query_selector_all(sel))
            if count > 0:
                card_sel = sel
                print(f"  [listing] Found {count} cards with selector: {sel}")
                break
        except Exception:
            continue

    if not card_sel:
        print("  [listing] WARNING: No vehicle cards found with known selectors.")
        body_text = await page.inner_text("body")
        print(body_text[:2000])
        return vehicles

    cards = await page.query_selector_all(card_sel)

    for card in cards:
        try:
            vehicle = await _extract_card_data(card, page)
            if vehicle:
                vehicles.append(vehicle)
        except Exception as e:
            print(f"  [listing] Error extracting card: {e}")

    page_num = 1
    while True:
        next_btn = await page.query_selector(
            "a[aria-label='Next page'], button[aria-label='Next'], "
            "[rel='next'], a:has-text('Next'), button:has-text('Next'), "
            "[data-testid='pagination-next']"
        )
        if not next_btn:
            break
        is_disabled = await next_btn.get_attribute("disabled")
        if is_disabled is not None:
            break
        page_num += 1
        print(f"  [listing] Loading page {page_num}...")
        await next_btn.click()
        await short_delay()
        try:
            await page.wait_for_selector(card_sel, timeout=10000)
        except Exception:
            break
        cards = await page.query_selector_all(card_sel)
        for card in cards:
            try:
                vehicle = await _extract_card_data(card, page)
                if vehicle:
                    vehicles.append(vehicle)
            except Exception as e:
                print(f"  [listing] Error extracting card p{page_num}: {e}")

    return vehicles


async def _extract_card_data(card, page: Page) -> Optional[dict]:
    async def text(selector: str) -> Optional[str]:
        try:
            el = await card.query_selector(selector)
            return (await el.inner_text()).strip() if el else None
        except Exception:
            return None

    async def attr(selector: str, attribute: str) -> Optional[str]:
        try:
            el = await card.query_selector(selector)
            return await el.get_attribute(attribute) if el else None
        except Exception:
            return None

    title = await text("[class*='title'], [class*='name'], h2, h3, h4")
    make = model = None
    year = None
    if title:
        year = parse_year(title)
        clean = re.sub(r"(19|20)\d{2}", "", title).strip()
        parts = clean.split(None, 1)
        if len(parts) >= 2:
            make, model = parts[0], parts[1]
        elif len(parts) == 1:
            make = parts[0]

    if not make:
        make = await text("[class*='make'], [data-testid*='make']")
    if not model:
        model = await text("[class*='model'], [data-testid*='model']")

    price_text = await text(
        "[class*='price'], [class*='Price'], [data-testid*='price'], "
        "span:has-text('From $'), p:has-text('From $'), div:has-text('From $')"
    )
    headline_price = parse_price(price_text)

    availability = await text(
        "[class*='availability'], [class*='badge'], [class*='status'], "
        "[data-testid*='availability'], span:has-text('Available')"
    )

    href = await attr("a", "href")
    if not href:
        try:
            tag = await card.evaluate("el => el.tagName.toLowerCase()")
            if tag == "a":
                href = await card.get_attribute("href")
        except Exception:
            pass
    detail_url = urljoin(BASE_URL, href) if href else None

    if not make and not model and not detail_url:
        return None

    return {
        "make": safe_get(make),
        "model": safe_get(model),
        "year": year,
        "headline_price_per_week": headline_price,
        "availability": safe_get(availability),
        "detail_page_url": detail_url,
    }


async def _scrape_detail_page(page: Page, url: str) -> list[KarmoTier]:
    tiers = []

    await page.goto(url, timeout=30000, wait_until="domcontentloaded")
    await page.wait_for_timeout(3000)
    await page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
    await page.wait_for_timeout(1000)

    tier_selectors = [
        "[data-testid*='plan']",
        "[class*='PlanCard']",
        "[class*='plan-card']",
        "[class*='SubscriptionPlan']",
        "[class*='subscription-plan']",
        "[class*='PricingTier']",
        "[class*='pricing-tier']",
        "[class*='PricingCard']",
        "[class*='pricing-card']",
        "section:has([class*='price']):has([class*='term'])",
    ]

    tier_els = []
    for sel in tier_selectors:
        try:
            els = await page.query_selector_all(sel)
            if els:
                tier_els = els
                break
        except Exception:
            continue

    if tier_els:
        for el in tier_els:
            tier = await _extract_tier(el)
            if tier:
                tiers.append(tier)
    else:
        tier = await _extract_tier_fallback(page)
        if tier:
            tiers.append(tier)

    return tiers


async def _extract_tier(el) -> Optional[KarmoTier]:
    async def text(selector: str) -> Optional[str]:
        try:
            node = await el.query_selector(selector)
            return (await node.inner_text()).strip() if node else None
        except Exception:
            return None

    plan_name = await text(
        "[class*='label'], [class*='name'], [class*='title'], "
        "[class*='badge'], h2, h3, h4, strong"
    )

    price_text = await text(
        "[class*='price'], [class*='Price'], [data-testid*='price'], "
        "span:has-text('$'), p:has-text('$')"
    )
    weekly_price = parse_price(price_text)

    term_text = await text(
        "[class*='term'], [class*='Term'], [data-testid*='term'], "
        "span:has-text('month'), p:has-text('month'), li:has-text('month')"
    )
    min_term = parse_int(term_text)

    km_text = await text(
        "[class*='km'], [class*='kilometre'], [class*='kilometer'], "
        "span:has-text('km'), p:has-text('km'), li:has-text('km/wk')"
    )
    weekly_km = parse_int(km_text)

    excess_text = await text(
        "[class*='excess'], span:has-text('per km'), "
        "p:has-text('per km'), li:has-text('¢/km'), li:has-text('/km')"
    )
    excess_rate = None
    if excess_text:
        cent_match = re.search(r"(\d+(?:\.\d+)?)\s*[¢c]/km", excess_text, re.I)
        if cent_match:
            excess_rate = float(cent_match.group(1)) / 100
        else:
            excess_rate = parse_price(excess_text)

    if not weekly_price and not plan_name:
        return None

    return KarmoTier(
        plan_name=safe_get(plan_name),
        weekly_price=weekly_price,
        min_term_months=min_term,
        weekly_km_included=weekly_km,
        excess_km_rate=excess_rate,
    )


async def _extract_tier_fallback(page: Page) -> Optional[KarmoTier]:
    async def find_text(patterns: list[str]) -> Optional[str]:
        for pat in patterns:
            try:
                el = await page.query_selector(pat)
                if el:
                    return (await el.inner_text()).strip()
            except Exception:
                pass
        return None

    price_text = await find_text([
        "[class*='price']", "span:has-text('$')",
        "[data-testid*='price']",
    ])
    weekly_price = parse_price(price_text)

    if not weekly_price:
        return None

    term_text = await find_text(["span:has-text('month')", "p:has-text('month')"])
    km_text = await find_text(["span:has-text('km')", "li:has-text('km')"])
    excess_text = await find_text(["span:has-text('per km')", "li:has-text('/km')"])

    excess_rate = None
    if excess_text:
        cent_match = re.search(r"(\d+(?:\.\d+)?)\s*[¢c]/km", excess_text, re.I)
        excess_rate = (float(cent_match.group(1)) / 100
                       if cent_match else parse_price(excess_text))

    return KarmoTier(
        plan_name=None,
        weekly_price=weekly_price,
        min_term_months=parse_int(term_text),
        weekly_km_included=parse_int(km_text),
        excess_km_rate=excess_rate,
    )


async def scrape_karmo(errors: list) -> list[KarmoListing]:
    listings: list[KarmoListing] = []
    ts = timestamp()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(**get_browser_context_kwargs())
        page = await context.new_page()

        print("\n[karmo] Stage 0: Investigating network requests...")
        api_calls = await _investigate_apis(page)

        if api_calls:
            print(f"[karmo] Captured {len(api_calls)} JSON API call(s):")
            for c in api_calls:
                print(f"  GET {c['url'][:100]}")
        else:
            print("[karmo] No JSON API calls detected — will use DOM scraping.")

        use_api = False
        if api_calls:
            api_listings = await _scrape_via_api(api_calls)
            if api_listings:
                print(f"[karmo] API-based extraction: {len(api_listings)} vehicles")
                use_api = True
                has_tiers = any(lst.tiers for lst in api_listings)
                if has_tiers:
                    print("[karmo] Tiers found in API response — skipping detail pages")
                    for lst in api_listings:
                        lst.scraped_at = ts
                    await browser.close()
                    return api_listings
                raw_vehicles = [
                    {
                        "make": lst.make,
                        "model": lst.model,
                        "year": lst.year,
                        "headline_price_per_week": None,
                        "availability": lst.availability,
                        "detail_page_url": lst.detail_page_url,
                    }
                    for lst in api_listings
                ]
            else:
                print("[karmo] Could not extract from API — falling back to DOM")

        if not use_api:
            print("[karmo] Stage 1: Scraping listing page (DOM)...")
            await page.goto(LISTING_URL, timeout=30000, wait_until="domcontentloaded")
            await _try_set_sydney(page)
            await page.wait_for_timeout(4000)
            raw_vehicles = await _scrape_listing_page_dom(page)

        print(f"[karmo] Found {len(raw_vehicles)} vehicles in Stage 1")

        print("[karmo] Stage 2: Scraping detail pages...")
        total = len(raw_vehicles)
        for i, v in enumerate(raw_vehicles, 1):
            url = v.get("detail_page_url")
            make = v.get("make", "")
            model = v.get("model", "")
            print(f"  Scraping vehicle {i}/{total}: {make} {model}...")

            tiers: list[KarmoTier] = []
            if url:
                try:
                    detail_page = await context.new_page()
                    tiers = await _scrape_detail_page(detail_page, url)
                    await detail_page.close()
                except Exception as e:
                    append_error(errors, url or "unknown", str(e))
            else:
                append_error(errors, "no_url", f"{make} {model} has no detail URL")

            listing = KarmoListing(
                scraped_at=ts,
                make=v.get("make"),
                model=v.get("model"),
                year=v.get("year"),
                detail_page_url=url,
                availability=v.get("availability"),
                tiers=tiers,
            )
            listings.append(listing)

            if i < total:
                await random_delay()

        await browser.close()

    return listings
