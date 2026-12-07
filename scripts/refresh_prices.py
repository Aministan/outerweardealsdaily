#!/usr/bin/env python3
"""Re-read prices from plain merchant product pages.

Fetches each product URL in data/links.json. Never requests an affiliate
tracking URL. A price is written only when that product page shows one.
A blocked page or a page with no price clears the stored price.
"""
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import links

ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "data" / "links.json"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
MAX_BYTES = 3_000_000
AFFILIATE_KEYS = {
    "awinmid", "awinaffid", "clickref", "ued", "sid", "cjevent",
    "ranmid", "raneaid", "clickid", "irclickid", "partnerid",
}
PRICE_LABELS = {
    "Listed price": "price",
    "Current price on the page": "price",
    "Lowest current price on the page": "price",
    "Original price on the page": "compare_at",
    "Lowest original price on the page": "compare_at",
    "Highest current price on the page": "price_high",
    "Highest original price on the page": "compare_high",
}
DOLLAR_RE = re.compile(r"\$\s*\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?")
# A free-shipping threshold is not the product price. Other dollar amounts stay hidden.
SHIPPING_OVER_RE = re.compile(
    r"shipping\s+(?:applies\s+)?(?:on\s+orders\s+)?over\s+(\$\s*\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?)",
    re.I,
)
SCRIPT_RE = re.compile(r"<script\b([^>]*)>(.*?)</script>", re.I | re.S)
TYPE_RE = re.compile(r"type\s*=\s*['\"]([^'\"]+)['\"]", re.I)
ID_RE = re.compile(r"id\s*=\s*['\"]([^'\"]+)['\"]", re.I)


class RefuseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if links.safe_request_url(newurl) is None:
            raise urllib.error.HTTPError(newurl, code, "refusing redirect", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def now_stamp():
    return datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def norm_url(url):
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    path = urllib.parse.unquote(parsed.path or "").rstrip("/").lower()
    if path.endswith(".html"):
        path = path[:-5]
    return host, path


def paths_match(a, b):
    if not a or not b:
        return False
    return norm_url(a) == norm_url(b)


def affiliate_query(url):
    parsed = urllib.parse.urlparse(url)
    keys = {key.lower() for key, _ in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)}
    return keys & AFFILIATE_KEYS


def fetch(url):
    safe = links.safe_request_url(url)
    if safe is None or affiliate_query(url):
        return "refused", url, ""
    req = urllib.request.Request(safe, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })
    opener = urllib.request.build_opener(RefuseRedirect)
    try:
        with opener.open(req, timeout=35) as resp:
            final = resp.geturl()
            if links.safe_request_url(final) is None or affiliate_query(final):
                return "refused", final, ""
            raw = resp.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raw = raw[:MAX_BYTES]
            return resp.status, final, raw.decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        if links.safe_request_url(getattr(exc, "url", "") or url) is None:
            return "refused", url, ""
        return exc.code, url, ""
    except Exception as exc:
        return "error", f"{type(exc).__name__}: {exc}", ""


def scripts(page):
    for attrs, body in SCRIPT_RE.findall(page):
        type_match = TYPE_RE.search(attrs)
        kind = type_match.group(1).lower() if type_match else ""
        id_match = ID_RE.search(attrs)
        yield kind, (id_match.group(1) if id_match else ""), body


def loads_json(text):
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        try:
            return json.loads(html.unescape(cleaned))
        except json.JSONDecodeError:
            return None


def as_number(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.replace(",", "").replace("$", "").strip()
        if re.fullmatch(r"\d+(?:\.\d+)?", text):
            return float(text)
    return None


def money_cents(value):
    number = as_number(value)
    if number is None:
        return None
    return int(round(number * 100))


def close(a, b):
    if a is None or b is None:
        return False
    return abs(a - b) < 0.02


def clean_money(value):
    number = round(float(value) + 1e-9, 2)
    if abs(number - round(number)) < 0.001:
        return float(int(round(number)))
    return number


def types_of(node):
    raw = node.get("@type")
    values = raw if isinstance(raw, list) else [raw]
    out = []
    for value in values:
        if isinstance(value, str):
            out.append(value.split("/")[-1])
    return out


def collect_products(node, out):
    if isinstance(node, list):
        for item in node:
            collect_products(item, out)
        return
    if not isinstance(node, dict):
        return
    if "Product" in types_of(node):
        out.append(node)
    for key, value in node.items():
        if key == "offers":
            continue
        if isinstance(value, (dict, list)):
            collect_products(value, out)


def iter_offers(offers):
    if isinstance(offers, list):
        for item in offers:
            yield from iter_offers(item)
    elif isinstance(offers, dict):
        yield offers


def availability(value):
    if not isinstance(value, str):
        return None
    low = value.lower()
    if "outofstock" in low or "soldout" in low or "discontinued" in low:
        return False
    if "instock" in low or "limitedavailability" in low or "preorder" in low or "onlineonly" in low:
        return True
    return None


def list_price(offer):
    spec = offer.get("priceSpecification")
    specs = spec if isinstance(spec, list) else [spec]
    for item in specs:
        if not isinstance(item, dict):
            continue
        label = " ".join(types_of(item) + [str(item.get("priceType") or ""), str(item.get("name") or "")])
        if "ListPrice" in label or "Strikethrough" in label or "compare" in label.lower():
            amount = as_number(item.get("price"))
            if amount:
                return amount
    for key in ("listPrice", "compareAtPrice", "highPrice"):
        # highPrice on an Offer is not a list price. Only explicit list fields.
        if key == "highPrice":
            continue
        amount = as_number(offer.get(key))
        if amount:
            return amount
    return None


def offer_price(offer):
    if "lowPrice" in offer and "price" not in offer:
        amount = as_number(offer.get("lowPrice"))
        high = as_number(offer.get("highPrice"))
        currency = offer.get("priceCurrency")
        return amount, high, currency, availability(offer.get("availability")), None
    amount = as_number(offer.get("price"))
    currency = offer.get("priceCurrency")
    return amount, None, currency, availability(offer.get("availability")), list_price(offer)


def usd(currency):
    if currency is None:
        return True
    return str(currency).upper() == "USD"


def reading_from_variants(rows):
    """rows: dicts with price, compare, available. Prices already in dollars."""
    usable = [row for row in rows if row.get("price")]
    if not usable:
        return None
    priced_rows = usable
    available = [row for row in usable if row.get("available") is True]
    if available:
        priced_rows = available
        in_stock = True
    elif any(row.get("available") is False for row in usable) and not available:
        in_stock = False
        priced_rows = usable
    else:
        in_stock = None
    priced_rows = sorted(priced_rows, key=lambda row: (row["price"], row.get("compare") or 0))
    low = priced_rows[0]
    high = max(priced_rows, key=lambda row: row["price"])
    price = clean_money(low["price"])
    compare = low.get("compare")
    compare = clean_money(compare) if compare and compare > price + 0.009 else None
    price_high = clean_money(high["price"]) if high["price"] > price + 0.009 else None
    compare_high = high.get("compare")
    if price_high and compare_high and compare_high > high["price"] + 0.009:
        compare_high = clean_money(compare_high)
    else:
        compare_high = None
    return {
        "price": price,
        "compare_at": compare,
        "price_high": price_high,
        "compare_high": compare_high,
        "in_stock": in_stock,
        "source": "product-json" if rows and rows[0].get("source") == "product-json" else "json-ld",
    }


def parse_product_json(page, request_url):
    found = []
    for kind, script_id, body in scripts(page):
        if "application/json" not in kind or not script_id.startswith("ProductJson-"):
            continue
        data = loads_json(body)
        if not isinstance(data, dict):
            continue
        handle = (data.get("handle") or "").lower()
        if handle and handle not in urllib.parse.urlparse(request_url).path.lower():
            continue
        variants = data.get("variants") or []
        raw = []
        for variant in variants:
            price = variant.get("price")
            compare = variant.get("compare_at_price")
            if isinstance(price, bool) or price is None:
                continue
            raw.append((price, compare, variant.get("available")))
        if not raw:
            continue
        ints = [price for price, _, _ in raw if isinstance(price, int) and not isinstance(price, bool)]
        as_cents = []
        as_dollars = []
        for price, compare, available in raw:
            if isinstance(price, int) and not isinstance(price, bool):
                as_cents.append((price / 100.0, None if compare in (None, 0) else (compare / 100.0 if isinstance(compare, int) else as_number(compare)), available))
                as_dollars.append((float(price), None if not compare else float(compare), available))
            else:
                amount = as_number(price)
                comp = as_number(compare)
                if amount:
                    as_cents.append((amount, comp, available))
                    as_dollars.append((amount, comp, available))
        # Shopify ProductJson prices are cents. A later cross-check can reject a bad scale.
        chosen = as_cents if ints else as_dollars
        rows = [
            {"price": price, "compare": compare if compare and compare > price else None, "available": available, "source": "product-json"}
            for price, compare, available in chosen
            if price and price > 0
        ]
        parsed = reading_from_variants(rows)
        if parsed:
            parsed["scales"] = {
                "cents": reading_from_variants([
                    {"price": price, "compare": compare if compare and compare > price else None, "available": available, "source": "product-json"}
                    for price, compare, available in as_cents if price and price > 0
                ]),
                "dollars": reading_from_variants([
                    {"price": price, "compare": compare if compare and compare > price else None, "available": available, "source": "product-json"}
                    for price, compare, available in as_dollars if price and price > 0
                ]) if ints else None,
            }
            found.append(parsed)
    return found[0] if found else None


def product_urls(product):
    urls = []
    if isinstance(product.get("url"), str):
        urls.append(product["url"])
    for offer in iter_offers(product.get("offers")):
        if isinstance(offer.get("url"), str):
            urls.append(offer["url"])
    return urls


def parse_jsonld(page, request_url):
    products = []
    for kind, _, body in scripts(page):
        if "ld+json" not in kind:
            continue
        data = loads_json(body)
        if data is None:
            continue
        collect_products(data, products)
    if not products:
        return None
    matched_by_product_url = []
    matched_by_offer = []
    for product in products:
        own = product.get("url") if isinstance(product.get("url"), str) else ""
        if own and paths_match(own, request_url):
            matched_by_product_url.append(product)
            continue
        if any(paths_match(url, request_url) for url in product_urls(product)):
            matched_by_offer.append(product)
    chosen = matched_by_product_url or matched_by_offer
    if not chosen and len(products) == 1:
        chosen = products
    if not chosen:
        return None
    rows = []
    for product in chosen:
        for offer in iter_offers(product.get("offers")):
            amount, high, currency, stock, listed = offer_price(offer)
            if not usd(currency):
                continue
            if amount is None or amount <= 0 or amount > 20000:
                continue
            rows.append({
                "price": amount,
                "compare": listed,
                "available": stock,
                "high": high,
                "source": "json-ld",
            })
            if high and high > amount:
                rows.append({"price": high, "compare": None, "available": stock, "source": "json-ld"})
    return reading_from_variants(rows)


def parse_og(page):
    amount = re.search(r"property=['\"]og:price:amount['\"][^>]*content=['\"]([^'\"]+)", page, re.I)
    if not amount:
        amount = re.search(r"content=['\"]([^'\"]+)['\"][^>]*property=['\"]og:price:amount['\"]", page, re.I)
    if not amount:
        return None
    currency = re.search(r"property=['\"]og:price:currency['\"][^>]*content=['\"]([^'\"]+)", page, re.I)
    if not currency:
        currency = re.search(r"content=['\"]([^'\"]+)['\"][^>]*property=['\"]og:price:currency['\"]", page, re.I)
    code = currency.group(1).strip().upper() if currency else None
    if code and code != "USD":
        return None
    number = as_number(amount.group(1))
    if number is None or number <= 0 or number > 20000:
        return None
    return {"price": clean_money(number), "currency": code or "USD"}


def block_title(page):
    match = re.search(r"<title>([^<]{0,180})", page, re.I)
    title = html.unescape(match.group(1)).strip().lower() if match else ""
    markers = ("access denied", "just a moment", "attention required", "px-captcha", "access to this page has been denied")
    return title, any(marker in title for marker in markers)


def extract(page, request_url, final_url):
    if not page:
        return {"status": "blocked", "detail": "empty"}
    title, blocked = block_title(page)
    if blocked or "px-captcha" in page[:2500].lower():
        return {"status": "blocked", "detail": title or "captcha"}
    if not paths_match(final_url, request_url):
        return {"status": "no-price", "detail": "redirected away from the product url"}
    product_json = parse_product_json(page, request_url)
    jsonld = parse_jsonld(page, request_url)
    og = parse_og(page)
    if product_json and product_json.get("scales"):
        reference = None
        if jsonld:
            reference = jsonld["price"]
        elif og:
            reference = og["price"]
        scales = product_json["scales"]
        if reference is not None:
            if scales.get("cents") and close(scales["cents"]["price"], reference):
                product_json = scales["cents"]
            elif scales.get("dollars") and close(scales["dollars"]["price"], reference):
                product_json = scales["dollars"]
            else:
                return {"status": "ambiguous", "detail": "product json disagreed with the page price"}
        else:
            product_json = scales.get("cents") or product_json
    if product_json and jsonld and not close(product_json["price"], jsonld["price"]):
        return {"status": "ambiguous", "detail": "product json and json-ld disagreed"}
    chosen = product_json or jsonld
    if chosen is None and og:
        chosen = {
            "price": og["price"],
            "compare_at": None,
            "price_high": None,
            "compare_high": None,
            "in_stock": None,
            "source": "og:price:amount",
        }
    if chosen is None:
        return {"status": "no-price", "detail": "no usd price on the product page"}
    if og and not close(og["price"], chosen["price"]):
        return {"status": "ambiguous", "detail": "og:price disagreed with the structured price"}
    if chosen["price"] <= 0 or chosen["price"] > 20000:
        return {"status": "no-price", "detail": "price out of range"}
    chosen["status"] = "shown"
    chosen["detail"] = chosen.get("source") or "page"
    return chosen


def allowed_cents(reading):
    if reading.get("status") != "shown":
        return set()
    values = [reading.get("price"), reading.get("compare_at"), reading.get("price_high"), reading.get("compare_high")]
    return {money_cents(value) for value in values if value}


ABBREV_RE = re.compile(r"\b(?:Dr|Mr|Mrs|Ms|St|vs|Inc|Jr|Sr)\.$")


def shipping_cents(text):
    found = set()
    for match in SHIPPING_OVER_RE.finditer(text or ""):
        cents = money_cents(match.group(1))
        if cents is not None:
            found.add(cents)
    return found


def sentence_ok(sentence, allowed):
    amounts = DOLLAR_RE.findall(sentence)
    if not amounts:
        return True
    allowed = set(allowed) | shipping_cents(sentence)
    if not allowed:
        return False
    for raw in amounts:
        if money_cents(raw) not in allowed:
            return False
    return True


def split_sentences(text):
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z])", (text or "").strip())
    merged = []
    for part in parts:
        if merged and ABBREV_RE.search(merged[-1]):
            merged[-1] = merged[-1] + " " + part
        else:
            merged.append(part)
    return [part for part in merged if part]


def strip_price_words(sentence):
    cleaned = sentence
    cleaned = re.sub(
        r",?\s*with\s+\$\s*[\d,]+(?:\.\d{1,2})?\s+shown as the original price",
        "",
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(r"\s+at\s+a\s+regular\s+price\s+of\s+\$\s*[\d,]+(?:\.\d{1,2})?", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s+at\s+\$\s*[\d,]+(?:\.\d{1,2})?", "", cleaned, flags=re.I)
    cleaned = re.sub(r"The (?:same )?page showed\s+\$\s*[\d,]+(?:\.\d{1,2})?[^.]*", "", cleaned, flags=re.I)
    cleaned = DOLLAR_RE.sub("", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([,.;])", r"\1", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,")
    if cleaned and cleaned[-1] not in ".!?":
        cleaned += "."
    return cleaned


def sync_summary(product, reading):
    allowed = allowed_cents(reading)
    kept = []
    for sentence in split_sentences(product.get("summary") or ""):
        if reading.get("status") != "shown" and re.search(r"out of stock", sentence, re.I):
            continue
        if sentence_ok(sentence, allowed):
            kept.append(sentence)
            continue
        cleaned = strip_price_words(sentence)
        if DOLLAR_RE.search(cleaned):
            continue
        if len(re.sub(r"[^A-Za-z0-9]", "", cleaned)) < 24:
            continue
        kept.append(cleaned)
    product["summary"] = " ".join(kept).strip()


def format_money(value):
    return f"${value:,.2f}"


def sync_specs(product, reading):
    allowed = allowed_cents(reading)
    values = {
        "price": reading.get("price"),
        "compare_at": reading.get("compare_at"),
        "price_high": reading.get("price_high"),
        "compare_high": reading.get("compare_high"),
    }
    specs = []
    for pair in product.get("specs") or []:
        if not isinstance(pair, list) or len(pair) < 2:
            continue
        label, value = pair[0], pair[1]
        if label == "Availability on the page" and reading.get("status") != "shown":
            continue
        key = PRICE_LABELS.get(label)
        if key:
            amount = values.get(key)
            if amount is None:
                continue
            specs.append([label, format_money(amount)])
            continue
        if isinstance(value, str) and DOLLAR_RE.search(value) and not sentence_ok(value, allowed):
            continue
        specs.append([label, value])
    product["specs"] = specs


def apply_reading(product, reading, stamp):
    status = reading.get("status")
    product["price_checked"] = stamp
    product["price_status"] = status
    if status == "shown":
        product["price"] = reading["price"]
        product["compare_at"] = reading.get("compare_at")
        product["in_stock"] = reading.get("in_stock")
        product["price_source"] = "merchant product page"
        if "price_high" in product or reading.get("price_high"):
            product["price_high"] = reading.get("price_high")
        if "compare_high" in product or reading.get("compare_high"):
            product["compare_high"] = reading.get("compare_high")
    else:
        product["price"] = None
        product["compare_at"] = None
        product["in_stock"] = None
        product["price_source"] = None
        if "price_high" in product:
            product["price_high"] = None
        if "compare_high" in product:
            product["compare_high"] = None
    sync_summary(product, reading if status == "shown" else {"status": status})
    sync_specs(product, reading if status == "shown" else {"status": status})


def read_product(slug, product):
    url = product.get("url")
    if not isinstance(url, str) or not url:
        return slug, {"status": "no-url", "detail": "no product url"}
    if links.safe_request_url(url) is None or affiliate_query(url):
        return slug, {"status": "refused", "detail": "url is not a plain product page"}
    status, final, page = fetch(url)
    if status == "refused":
        return slug, {"status": "refused", "detail": "refused tracking url"}
    if status in (401, 403, 429, 503) or status == "error":
        return slug, {"status": "blocked", "detail": str(status)}
    if status == 404:
        return slug, {"status": "no-price", "detail": "404"}
    if status != 200:
        return slug, {"status": "blocked", "detail": f"http {status}"}
    reading = extract(page, url, final)
    return slug, reading


def main():
    dry = "--dry-run" in sys.argv
    links.self_check()
    if links.safe_request_url("https://www.awin1.com/cread.php?awinmid=1&awinaffid=1") is not None:
        raise SystemExit("refresh script was willing to request an awin url")
    if not sentence_ok("Free standard shipping applies on orders over $100.", {16999}):
        raise SystemExit("a shipping threshold would be stripped")
    if sentence_ok("Hunter lists the boot at $225.00.", {16999}):
        raise SystemExit("a replaced price would be kept")
    if sentence_ok("Listed at $225.00 with free shipping over $100.", {16999}):
        raise SystemExit("a replaced price rode along with a shipping threshold")
    data = json.loads(DATA_PATH.read_text())
    stamp = now_stamp()
    products = data["products"]
    results = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(read_product, slug, product) for slug, product in products.items()]
        for future in as_completed(futures):
            slug, reading = future.result()
            results[slug] = reading
    counts = {}
    for slug in products:
        reading = results[slug]
        counts[reading["status"]] = counts.get(reading["status"], 0) + 1
        price = reading.get("price")
        extra = ""
        if price is not None:
            extra = f" price={price}"
            if reading.get("compare_at"):
                extra += f" compare={reading['compare_at']}"
            if reading.get("price_high"):
                extra += f" high={reading['price_high']}"
            if reading.get("in_stock") is False:
                extra += " out-of-stock"
        print(f"{reading['status']:10} {slug}{extra} ({reading.get('detail')})")
        if not dry:
            apply_reading(products[slug], reading, stamp)
    print("counts", counts)
    if dry:
        print("dry-run; data/links.json not written")
        return
    data["site"]["price_checked"] = stamp
    if not data["site"].get("content_updated"):
        data["site"]["content_updated"] = stamp[:10]
    notes = data.setdefault("notes", {})
    notes["prices"] = (
        "price is null when the merchant page did not show a number or the request was blocked. "
        "scripts/refresh_prices.py reads plain product URLs only and sets price_checked. Do not invent a price."
    )
    awin = notes.get("awin") or ""
    awin = re.sub(r"Prices for these products were read from the merchant product pages on \d{4}-\d{2}-\d{2}\.", "", awin).strip()
    notes["awin"] = awin
    DATA_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {DATA_PATH} checked={stamp}")


if __name__ == "__main__":
    main()
