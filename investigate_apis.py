"""
Network investigation script: intercept XHR/fetch requests on both sites
to determine if clean JSON APIs exist for pricing data.
"""
import asyncio
import json
from urllib.parse import urlparse
from playwright.async_api import async_playwright


async def investigate_site(name: str, url: str, wait_for: str = None):
    print(f"\n{'='*60}")
    print(f"INVESTIGATING: {name}")
    print(f"URL: {url}")
    print(f"{'='*60}")

    api_calls = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/121.0.0.0 Safari/537.36"
        )
        page = await context.new_page()

        def on_request(request):
            resource_type = request.resource_type
            req_url = request.url
            if resource_type in ("xhr", "fetch"):
                parsed = urlparse(req_url)
                api_calls.append({
                    "type": resource_type,
                    "method": request.method,
                    "url": req_url,
                    "path": parsed.path,
                    "query": parsed.query,
                })

        async def on_response(response):
            resp_url = response.url
            content_type = response.headers.get("content-type", "")
            if "json" in content_type and response.status == 200:
                parsed = urlparse(resp_url)
                if parsed.path not in [c["path"] for c in api_calls]:
                    return  # only log if it was an XHR/fetch
                try:
                    body = await response.json()
                    # Find matching call and annotate
                    for call in api_calls:
                        if call["url"] == resp_url:
                            call["response_sample"] = json.dumps(body)[:500]
                            call["response_keys"] = (
                                list(body.keys()) if isinstance(body, dict)
                                else f"list[{len(body)}]"
                            )
                except Exception:
                    pass

        page.on("request", on_request)
        page.on("response", on_response)

        try:
            await page.goto(url, timeout=30000, wait_until="domcontentloaded")
            # Wait for dynamic content to load
            await page.wait_for_timeout(5000)

            # Scroll to trigger lazy loading
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await page.wait_for_timeout(3000)
            await page.evaluate("window.scrollTo(0, 0)")
            await page.wait_for_timeout(2000)

        except Exception as e:
            print(f"  ERROR loading page: {e}")
        finally:
            await browser.close()

    print(f"\nFound {len(api_calls)} XHR/fetch requests:")
    if not api_calls:
        print("  (none)")
    for call in api_calls:
        print(f"\n  [{call['type'].upper()}] {call['method']} {call['url'][:120]}")
        if "response_keys" in call:
            print(f"    JSON keys: {call['response_keys']}")
        if "response_sample" in call:
            print(f"    Sample: {call['response_sample'][:300]}")

    # Highlight likely pricing/listing APIs
    pricing_candidates = [
        c for c in api_calls
        if any(kw in c["url"].lower() for kw in
               ["car", "vehicle", "listing", "product", "search",
                "inventory", "price", "subscription", "plan", "offer"])
    ]
    if pricing_candidates:
        print(f"\n*** LIKELY PRICING/LISTING API CANDIDATES ({len(pricing_candidates)}) ***")
        for c in pricing_candidates:
            print(f"  {c['method']} {c['url'][:120]}")
            if "response_keys" in c:
                print(f"    Keys: {c['response_keys']}")

    return api_calls


async def main():
    # Investigate Karmo
    karmo_calls = await investigate_site(
        "KARMO",
        "https://karmo.co/subscription-cars",
    )

    # Investigate Carbar
    carbar_calls = await investigate_site(
        "CARBAR",
        "https://www.carbar.com.au/cars",
    )

    print(f"\n{'='*60}")
    print("INVESTIGATION SUMMARY")
    print(f"{'='*60}")
    print(f"Karmo  — {len(karmo_calls)} API calls intercepted")
    print(f"Carbar — {len(carbar_calls)} API calls intercepted")

    karmo_json = [c for c in karmo_calls if "response_keys" in c]
    carbar_json = [c for c in carbar_calls if "response_keys" in c]
    print(f"Karmo  — {len(karmo_json)} returned JSON responses")
    print(f"Carbar — {len(carbar_json)} returned JSON responses")

    if karmo_json:
        print("\nKarmo JSON endpoints:")
        for c in karmo_json:
            print(f"  {c['url'][:100]}")
    if carbar_json:
        print("\nCarbar JSON endpoints:")
        for c in carbar_json:
            print(f"  {c['url'][:100]}")


if __name__ == "__main__":
    asyncio.run(main())
