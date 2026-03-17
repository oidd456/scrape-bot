"""
Carbar scraper — carbar.com.au/cars
...
"""
import asyncio
import re
from typing import Optional
from urllib.parse import urljoin, urlparse

from playwright.async_api import Page, async_playwright

from models import CarbarListing, CarbarPlan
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

LISTING_URL = "https://www.carbar.com.au/cars"
BASE_URL = "https://www.carbar.com.au"

API_HINTS = (
    "vehicle", "car", "listing", "search", "inventory",
    "subscription", "plan", "price", "offer", "product", "fleet",
)

BENEFIT_KEYWORDS = {
    "insurance": ["insurance", "insured", "comprehensive"],
    "rego":      ["rego", "registration", "registered"],
    "servicing": ["servic", "maintenance", "roadside"],
}


async def _intercept_requests(page: Page, captured: list) -> None:
    async def on_response(response):
        if response.status != 200:
            return
        content_type = response.headers.get("content-type", "")
        if "json" not in content_type:
            return
        url = response.url
        if not any(h in url.lower() for h in API_HINTS):
            return
        try:
            body = await response.json()
            parsed = urlparse(url)
            captured.append({"url": url, "path": parsed.path, "body": body})
        except Exception:
            pass

    page.on("response", on_response)


async def _investigate_apis(page: Page) -> list[dict]:
    captured: list[dict] = []
    await _intercept_requests(page, captured)

    print("  [investigate] Loading listing page...")
    await page.goto(LISTING_URL, timeout=30000, wait_until="domcontentloaded")
    await page.wait_for_timeout(5000)
    await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    await page.wait_for_timeout(2000)
    await page.evaluate("window.scrollTo(0, 0)")
    await page.wait_for_timeout(1000)

    return captured


async def _scrape_via_api(api_calls: list[dict]) -> Optional[list[CarbarListing]]:
    for call in api_calls:
        body = call.get("body")
        if not isinstance(body, dict):
            if isinstance(body, list) and len(body) > 0:
                body = {"items": body}
            else:
                continue

        for key in ("data", "vehicles", "cars", "results", "items",
                    "listings", "fleet", "inventory"):
            candidates = body.get(key)
            if isinstance(candidates, list) and len(candidates) > 0:
                sample = candidates[0]
                if isinstance(sample, dict):
                    print(f"  [api] Found listings API: {call['url']}")
                    print(f"        Key '{key}', {len(candidates)} records, "
                          f"sample keys: {list(sample.keys())[:10]}")
                    listings = _map_api_listings(candidates)
                    if listings:
                        return listings
    return None


def _map_api_listings(items: list[dict]) -> list[CarbarListing]:
    ts = timestamp()
    listings = []
    for item in items:
        make = (item.get("make") or item.get("brand") or
                item.get("manufacturer") or "")
        model = item.get("model") or item.get("modelName") or ""
        year = parse_year(str(item.get("year") or item.get("modelYear") or ""))
        body_type = (item.get("bodyType") or item.get("body_type") or
                     item.get("category") or "")
        fuel_type = (item.get("fuelType") or item.get("fuel_type") or
                     item.get("fuel") or "")
        transmission = (item.get("transmission") or item.get("gearbox") or "")
        state = (item.get("state") or item.get("location") or
                 item.get("region") or "")
        slug = (item.get("slug") or item.get("url") or item.get("path") or "")
        url = (urljoin(BASE_URL, slug)
               if slug and not slug.startswith("http") else slug)

        plans = _extract_api_plans(item)

        listings.append(CarbarListing(
            scraped_at=ts,
            make=safe_get(make),
            model=safe_get(model),
            year=year,
            body_type=safe_get(body_type),
            fuel_type=safe_get(fuel_type),
            transmission=safe_get(transmission),
            state=safe_get(state),
            detail_page_url=safe_get(url),
            plans=plans,
        ))
    return listings


def _extract_api_plans(item: dict) -> list[CarbarPlan]:
    plans = []
    plan_data = (item.get("plans") or item.get("subscriptions") or
                 item.get("pricing") or item.get("options") or [])
    if not isinstance(plan_data, list):
        return plans
    for p in plan_data:
        if not isinstance(p, dict):
            continue
        plan_text = " ".join(str(v) for v in p.values()).lower()
        plans.append(CarbarPlan(
            plan_type=p.get("name") or p.get("type") or p.get("label"),
            weekly_price=parse_price(
                str(p.get("weeklyPrice") or p.get("weekly") or
                    p.get("price") or "")
            ),
            upfront_fee=parse_price(
                str(p.get("upfrontFee") or p.get("upfront") or
                    p.get("bond") or "")
            ),
            weeks_advance_payment=str(p.get("weeksInAdvance") or
                                      p.get("advanceWeeks") or ""),
            total_min_cost=parse_price(
                str(p.get("totalMinCost") or p.get("minCost") or "")
            ),
            includes_insurance=_has_keyword(plan_text, "insurance"),
            includes_rego=_has_keyword(plan_text, "rego"),
            includes_servicing=_has_keyword(plan_text, "servic"),
        ))
    return plans


async def _scrape_listing_page_dom(page: Page) -> list[dict]:
    vehicles = []

    card_selectors = [
        "[data-testid='vehicle-card']",
        "[class*='VehicleCard']",
        "[class*='vehicle-card']",
        "[class*='CarCard']",
        "[class*='car-card']",
        "[class*='ListingCard']",
        "[class*='listing-card']",
        "article",
        "a[href*='/cars/']",
    ]
    card_sel = None
    for sel in card_selectors:
        try:
            await page.wait_for_selector(sel, timeout=8000)
            count = len(await page.query_selector_all(sel))
            if count > 2:
                card_sel = sel
                print(f"  [listing] Found {count} cards with selector: {sel}")
                break
        except Exception:
            continue

    if not card_sel:
        print("  [listing] WARNING: No vehicle cards found.")
        body_text = await page.inner_text("body")
        print(body_text[:2000])
        return vehicles

    loaded = set()
    page_num = 1

    while True:
        cards = await page.query_selector_all(card_sel)
        for card in cards:
            try:
                v = await _extract_card_data(card, page)
                if v and v.get("detail_page_url") not in loaded:
                    loaded.add(v.get("detail_page_url"))
                    vehicles.append(v)
            except Exception as e:
                print(f"  [listing] Card extraction error: {e}")

        load_more = await page.query_selector(
            "button:has-text('Load more'), button:has-text('Show more'), "
            "button:has-text('View more'), [data-testid='load-more']"
        )
        if load_more:
            page_num += 1
            print(f"  [listing] Clicking 'Load more' (page {page_num})...")
            await load_more.click()
            await short_delay()
            try:
                await page.wait_for_function(
                    f"document.querySelectorAll('{card_sel}').length > {len(loaded)}",
                    timeout=10000,
                )
            except Exception:
                break
            continue

        next_btn = await page.query_selector(
            "a[aria-label='Next page'], button[aria-label='Next'], "
            "[rel='next'], a:has-text('Next'), [data-testid='pagination-next']"
        )
        if next_btn:
            disabled = await next_btn.get_attribute("disabled")
            if disabled is not None:
                break
            page_num += 1
            print(f"  [listing] Navigating to page {page_num}...")
            await next_btn.click()
            await short_delay()
            try:
                await page.wait_for_selector(card_sel, timeout=10000)
            except Exception:
                break
            continue

        break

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

    body_type = await text(
        "[class*='body'], [class*='type'], [data-testid*='body'], "
        "span:has-text('Hatchback'), span:has-text('SUV'), "
        "span:has-text('Sedan'), span:has-text('Wagon')"
    )
    fuel_type = await text(
        "[class*='fuel'], [data-testid*='fuel'], "
        "span:has-text('Petrol'), span:has-text('Electric'), "
        "span:has-text('Hybrid'), span:has-text('Diesel')"
    )
    transmission = await text(
        "[class*='transmission'], [data-testid*='transmission'], "
        "span:has-text('Automatic'), span:has-text('Manual')"
    )
    state = await text(
        "[class*='state'], [class*='location'], [data-testid*='state'], "
        "span:has-text('NSW'), span:has-text('VIC'), "
        "span:has-text('QLD'), span:has-text('WA'), span:has-text('SA')"
    )

    price_text = await text(
        "[class*='price'], [data-testid*='price'], "
        "span:has-text('$'), p:has-text('$'), div:has-text('From $')"
    )
    headline_price = parse_price(price_text)

    href = await attr("a", "href")
    if not href:
        try:
            tag = await card.evaluate("el => el.tagName.toLowerCase()")
            if tag == "a":
                href = await card.get_attribute("href")
        except Exception:
            pass
    detail_url = urljoin(BASE_URL, href) if href else None

    if not make and not detail_url:
        return None

    return {
        "make": safe_get(make),
        "model": safe_get(model),
        "year": year,
        "body_type": safe_get(body_type),
        "fuel_type": safe_get(fuel_type),
        "transmission": safe_get(transmission),
        "state": safe_get(state),
        "headline_price_per_week": headline_price,
        "detail_page_url": detail_url,
    }


def _has_keyword(text: str, keyword: str) -> bool:
    return keyword.lower() in text.lower()


async def _scrape_detail_page(page: Page, url: str) -> list[CarbarPlan]:
    plans = []

    await page.goto(url, timeout=30000, wait_until="domcontentloaded")
    await page.wait_for_timeout(3000)
    await page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
    await page.wait_for_timeout(1000)

    try:
        page_text = (await page.inner_text("body")).lower()
    except Exception:
        page_text = ""

    plan_selectors = [
        "[data-testid*='plan']",
        "[data-testid*='subscription']",
        "[class*='PlanCard']",
        "[class*='plan-card']",
        "[class*='SubscriptionOption']",
        "[class*='subscription-option']",
        "[class*='PricingOption']",
        "[class*='pricing-option']",
        "[class*='PricingCard']",
        "[class*='PricingBox']",
    ]

    plan_els = []
    for sel in plan_selectors:
        try:
            els = await page.query_selector_all(sel)
            if els:
                plan_els = els
                break
        except Exception:
            continue

    if plan_els:
        for el in plan_els:
            plan = await _extract_plan(el, page_text)
            if plan:
                plans.append(plan)
    else:
        plan = await _extract_plan_fallback(page, page_text)
        if plan:
            plans.append(plan)

    return plans


async def _extract_plan(el, page_text: str) -> Optional[CarbarPlan]:
    async def text(selector: str) -> Optional[str]:
        try:
            node = await el.query_selector(selector)
            return (await node.inner_text()).strip() if node else None
        except Exception:
            return None

    plan_type = await text(
        "[class*='title'], [class*='label'], [class*='name'], "
        "[class*='type'], h2, h3, h4, strong"
    )

    price_text = await text(
        "[class*='price'], [class*='Price'], span:has-text('$')"
    )
    weekly_price = parse_price(price_text)

    upfront_text = await text(
        "[class*='upfront'], span:has-text('upfront'), "
        "p:has-text('upfront'), li:has-text('upfront')"
    )
    upfront_fee = parse_price(upfront_text)

    advance_text = await text(
        "span:has-text('week'), span:has-text('advance'), "
        "p:has-text('advance'), li:has-text('advance')"
    )
    weeks_advance = safe_get(advance_text)

    total_text = await text(
        "[class*='total'], span:has-text('total'), "
        "p:has-text('minimum cost'), li:has-text('total')"
    )
    total_min = parse_price(total_text)

    try:
        el_text = (await el.inner_text()).lower()
    except Exception:
        el_text = ""
    combined = el_text + " " + page_text

    includes_insurance = any(kw in combined for kw in BENEFIT_KEYWORDS["insurance"])
    includes_rego = any(kw in combined for kw in BENEFIT_KEYWORDS["rego"])
    includes_servicing = any(kw in combined for kw in BENEFIT_KEYWORDS["servicing"])

    if not weekly_price and not plan_type:
        return None

    return CarbarPlan(
        plan_type=safe_get(plan_type),
        weekly_price=weekly_price,
        upfront_fee=upfront_fee,
        weeks_advance_payment=weeks_advance,
        total_min_cost=total_min,
        includes_insurance=includes_insurance,
        includes_rego=includes_rego,
        includes_servicing=includes_servicing,
    )


async def _extract_plan_fallback(page: Page, page_text: str) -> Optional[CarbarPlan]:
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
        "[class*='price']", "span:has-text('$')", "[data-testid*='price']"
    ])
    weekly_price = parse_price(price_text)
    if not weekly_price:
        return None

    upfront_text = await find_text([
        "span:has-text('upfront')", "p:has-text('upfront')"
    ])
    advance_text = await find_text([
        "span:has-text('advance')", "p:has-text('weeks in advance')"
    ])
    total_text = await find_text([
        "span:has-text('total')", "p:has-text('minimum')"
    ])

    plan_type_text = await find_text([
        "[class*='subscription']", "h1", "h2",
        "p:has-text('subscription')", "p:has-text('plan')"
    ])

    includes_insurance = any(kw in page_text for kw in BENEFIT_KEYWORDS["insurance"])
    includes_rego = any(kw in page_text for kw in BENEFIT_KEYWORDS["rego"])
    includes_servicing = any(kw in page_text for kw in BENEFIT_KEYWORDS["servicing"])

    return CarbarPlan(
        plan_type=safe_get(plan_type_text),
        weekly_price=weekly_price,
        upfront_fee=parse_price(upfront_text),
        weeks_advance_payment=safe_get(advance_text),
        total_min_cost=parse_price(total_text),
        includes_insurance=includes_insurance,
        includes_rego=includes_rego,
        includes_servicing=includes_servicing,
    )


async def scrape_carbar(errors: list) -> list[CarbarListing]:
    listings: list[CarbarListing] = []
    ts = timestamp()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(**get_browser_context_kwargs())
        page = await context.new_page()

        print("\n[carbar] Stage 0: Investigating network requests...")
        api_calls = await _investigate_apis(page)

        if api_calls:
            print(f"[carbar] Captured {len(api_calls)} JSON API call(s):")
            for c in api_calls:
                print(f"  GET {c['url'][:100]}")
        else:
            print("[carbar] No JSON API calls detected — will use DOM scraping.")

        use_api = False
        raw_vehicles = []
        if api_calls:
            api_listings = await _scrape_via_api(api_calls)
            if api_listings:
                print(f"[carbar] API-based extraction: {len(api_listings)} vehicles")
                use_api = True
                has_plans = any(lst.plans for lst in api_listings)
                if has_plans:
                    print("[carbar] Plans found in API response — skipping detail pages")
                    for lst in api_listings:
                        lst.scraped_at = ts
                    await browser.close()
                    return api_listings
                raw_vehicles = [
                    {
                        "make": lst.make,
                        "model": lst.model,
                        "year": lst.year,
                        "body_type": lst.body_type,
                        "fuel_type": lst.fuel_type,
                        "transmission": lst.transmission,
                        "state": lst.state,
                        "detail_page_url": lst.detail_page_url,
                    }
                    for lst in api_listings
                ]
            else:
                print("[carbar] Could not extract from API — falling back to DOM")

        if not use_api:
            print("[carbar] Stage 1: Scraping listing page (DOM)...")
            await page.goto(LISTING_URL, timeout=30000, wait_until="domcontentloaded")
            await page.wait_for_timeout(4000)
            raw_vehicles = await _scrape_listing_page_dom(page)

        print(f"[carbar] Found {len(raw_vehicles)} vehicles in Stage 1")

        print("[carbar] Stage 2: Scraping detail pages...")
        total = len(raw_vehicles)
        for i, v in enumerate(raw_vehicles, 1):
            url = v.get("detail_page_url")
            make = v.get("make", "")
            model = v.get("model", "")
            print(f"  Scraping vehicle {i}/{total}: {make} {model}...")

            plans: list[CarbarPlan] = []
            if url:
                try:
                    detail_page = await context.new_page()
                    plans = await _scrape_detail_page(detail_page, url)
                    await detail_page.close()
                except Exception as e:
                    append_error(errors, url, str(e))
            else:
                append_error(errors, "no_url", f"{make} {model} has no detail URL")

            listing = CarbarListing(
                scraped_at=ts,
                make=v.get("make"),
                model=v.get("model"),
                year=v.get("year"),
                body_type=v.get("body_type"),
                fuel_type=v.get("fuel_type"),
                transmission=v.get("transmission"),
                state=v.get("state"),
                detail_page_url=url,
                plans=plans,
            )
            listings.append(listing)

            if i < total:
                await random_delay()

        await browser.close()

    return listings
