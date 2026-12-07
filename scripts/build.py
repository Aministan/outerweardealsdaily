#!/usr/bin/env python3
"""Render site/ from data/links.json.

SITE_URL is the origin (https://outerweardealsdaily.com).
PATH_PREFIX is empty on that domain. Set it only for a project-site path such as /outerweardealsdaily.
"""
import html
import json
import os
import re
import shutil
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import images
import links

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "data" / "links.json").read_text())
OUT = ROOT / "site"
SITE_URL = os.environ.get("SITE_URL", "https://outerweardealsdaily.com").rstrip("/")
PREFIX = os.environ.get("PATH_PREFIX", "").rstrip("/")
NAME = DATA["site"]["name"]
OWNER = DATA["site"]["owner"]
CHECKED = DATA["site"]["price_checked"]
# Date this generator's shared page content last changed. Not the build clock.
CONTENT_UPDATED = DATA["site"].get("content_updated") or "2026-12-03"
if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", CONTENT_UPDATED):
    raise SystemExit(f"content_updated is not a date: {CONTENT_UPDATED}")
FRESH_HOURS = 72
EASTERN = ZoneInfo("America/New_York")
DOLLAR_RE = re.compile(r"\$\s*\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?")
# A free-shipping threshold is not the product price. Other dollar amounts stay hidden.
SHIPPING_OVER_RE = re.compile(
    r"shipping\s+(?:applies\s+)?(?:on\s+orders\s+)?over\s+(\$\s*\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?)",
    re.I,
)
HOME_TITLE = "Winter coats, jackets and boots deals - December 2026"
JACKETS_TITLE = "Winter coats and jackets deals - December 2026"
BOOTS_TITLE = "Winter boots deals - December 2026"
GIFT_TITLE = "Holiday gifts: coats, jackets and boots - December 2026"
BF_PATH = "black-friday-outerwear-boot-deals"
BF_JACKETS = "black-friday-jacket-deals"
PAGE_LASTMOD = {}
PRODUCTS = DATA["products"]
MERCHANTS = DATA["merchants"]
PAGES = []

BANNED = (
    "anrdoezrs.net", "jdoqocy.com", "tkqlhce.com", "dpbolvw.net", "kqzyfj.com",
    "emjcd.com", "linksynergy.com", "amazon.", "ebay.", "walmart.",
    "nordstrom", "sephora.",
)
AWIN_HREF = re.compile(
    r"^https://www\.awin1\.com/cread\.php\?awinmid=(\d+)&awinaffid=3128392&clickref=([a-z0-9_-]+)&ued=(https%3A%2F%2F\S+)$"
)


def e(value):
    return html.escape(str(value if value is not None else ""), quote=True)


def money(value):
    return f"${value:,.2f}"


def href(path):
    path = path.strip("/")
    if not path:
        return PREFIX + "/" if PREFIX else "/"
    return f"{PREFIX}/{path}/"


def absolute(path):
    return SITE_URL + href(path)


def merchant(product):
    return MERCHANTS[product["merchant"]]


def priced(product):
    price = product.get("price")
    return isinstance(price, (int, float)) and not isinstance(price, bool)


def compare(product):
    was = product.get("compare_at")
    if not priced(product) or not isinstance(was, (int, float)) or isinstance(was, bool):
        return None
    if was <= product["price"]:
        return None
    return was


def checked_on(product):
    return product.get("price_checked") or CHECKED


def parse_checked(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def show_price(product):
    """Render a price only when this row was read within the last 72 hours."""
    if not priced(product):
        return False
    dt = parse_checked(product.get("price_checked"))
    if dt is None:
        return False
    return datetime.now(timezone.utc) - dt <= timedelta(hours=FRESH_HOURS)


def checked_phrase(value=None):
    dt = parse_checked(CHECKED if value is None else value)
    if dt is None:
        return str(CHECKED if value is None else value)
    return dt.astimezone(EASTERN).strftime("%B %-d, %Y")


def date_of(value):
    dt = parse_checked(value)
    if dt is None:
        return None
    return dt.astimezone(EASTERN).date().isoformat()


def hub_lastmod(products=None):
    dates = [CONTENT_UPDATED]
    for product in products or []:
        found = date_of(product.get("price_checked"))
        if found:
            dates.append(found)
    return max(dates)


def price_cents(value):
    if isinstance(value, str):
        value = value.replace("$", "").replace(",", "").strip()
    try:
        return int(round(float(value) * 100))
    except (TypeError, ValueError):
        return None


def allowed_price_cents(product):
    if not show_price(product):
        return set()
    found = {price_cents(product["price"])}
    was = compare(product)
    if was:
        found.add(price_cents(was))
    high = product.get("price_high")
    if isinstance(high, (int, float)) and not isinstance(high, bool) and high > product["price"]:
        found.add(price_cents(high))
        compare_high = product.get("compare_high")
        if isinstance(compare_high, (int, float)) and not isinstance(compare_high, bool) and compare_high > high:
            found.add(price_cents(compare_high))
    return {item for item in found if item is not None}


def shipping_cents(text):
    found = set()
    for match in SHIPPING_OVER_RE.finditer(text or ""):
        cents = price_cents(match.group(1))
        if cents is not None:
            found.add(cents)
    return found


def dollars_allowed(text, product):
    amounts = DOLLAR_RE.findall(text or "")
    if not amounts:
        return True
    allowed = allowed_price_cents(product) | shipping_cents(text)
    return bool(allowed) and all(price_cents(amount) in allowed for amount in amounts)


def visible_summary(product):
    text = (product.get("summary") or "").strip()
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)
    kept = [part for part in parts if part and dollars_allowed(part, product)]
    if kept:
        return " ".join(kept).strip()
    cleaned = DOLLAR_RE.sub("", text)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return re.sub(r"\s+([,.;])", r"\1", cleaned).strip()


def visible_specs(product):
    rows = []
    for label, value in product.get("specs") or []:
        if isinstance(value, str) and not dollars_allowed(value, product):
            continue
        rows.append((label, value))
    return rows


def absent_price_line(product):
    when = checked_phrase(checked_on(product))
    status = product.get("price_status")
    if status == "blocked":
        return f"The merchant page could not be read on {when}, so this page does not print a price"
    if status in ("no-price", "ambiguous", "refused"):
        return f"The merchant page did not show a price on {when}, so this page does not print one"
    if priced(product) and not show_price(product):
        return "The stored price is older than 72 hours, so this page does not print it"
    return "No price was on the merchant page we read, so we are not printing one"


def outbound(product, pagetype, pageslug, placement):
    sid = links.make_sid(pagetype, pageslug, placement, product=product["slug"])
    url = links.affiliate_url(
        product["url"], merchant(product).get("deep_link"), sid, merchant=merchant(product)
    )
    return url, sid, "sponsored nofollow noopener"


def button(product, pagetype, pageslug, placement, cls="btn"):
    url, sid, rel = outbound(product, pagetype, pageslug, placement)
    label = f"Buy at {merchant(product)['name']}" if show_price(product) else "Check today's price"
    if placement == "cta":
        label += " →"
    return (
        f'<a class="{cls}" rel="{rel}" target="_blank" data-sid="{e(sid)}" href="{e(url)}">{e(label)}</a>'
    )


def text_link(product, pagetype, pageslug, placement, label=None):
    url, sid, rel = outbound(product, pagetype, pageslug, placement)
    label = label or merchant(product)["name"]
    return f'<a rel="{rel}" target="_blank" data-sid="{e(sid)}" href="{e(url)}">{e(label)}</a>'


def deal_path(product):
    kind = "jacket" if product["category"] == "jacket" else "boot"
    return f"{kind}/{product['slug']}"


_JPEG_SIZE = {}


def for_sale(product):
    """False only when the merchant page said the item was out of stock."""
    return product.get("in_stock") is not False


def image_file(product):
    src = product.get("image") or ""
    if not src or src.startswith(("http://", "https://")):
        return None
    path = ROOT / src.lstrip("/")
    return path if path.is_file() else None


def image_src(product):
    path = image_file(product)
    if path is None:
        return ""
    rel = "/" + str(path.relative_to(ROOT)).replace("\\", "/")
    return f"{PREFIX}{rel}" if PREFIX else rel


def jpeg_size(path):
    key = str(path)
    if key in _JPEG_SIZE:
        return _JPEG_SIZE[key]
    width, height = 600, 600
    try:
        data = path.read_bytes()
    except OSError:
        data = b""
    sof = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in sof:
                height = int.from_bytes(data[i + 5:i + 7], "big")
                width = int.from_bytes(data[i + 7:i + 9], "big")
                break
            if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            length = int.from_bytes(data[i + 2:i + 4], "big")
            if length < 2:
                break
            i += 2 + length
    _JPEG_SIZE[key] = (width, height)
    return width, height


def img_tag(product, eager=False):
    src = image_src(product)
    path = image_file(product)
    if not src or path is None:
        return ""
    alt = product["name"]
    width, height = jpeg_size(path)
    extra = 'fetchpriority="high"' if eager else 'loading="lazy"'
    return f'<img {extra} decoding="async" src="{e(src)}" alt="{e(alt)}" width="{width}" height="{height}">'


def thumb_tag(product):
    """72px photo for a price-table row. Same file the product card already uses."""
    src = image_src(product)
    if not src:
        return ""
    alt = product["name"]
    return (
        f'<img class="thumb" loading="lazy" decoding="async" src="{e(src)}" alt="{e(alt)}" width="72" height="72">'
    )


CSS = """
:root{--ink:#1c1915;--muted:#5e584f;--line:#e4ddd2;--paper:#f7f3ec;--card:#fff;--accent:#9a3412;--accent-ink:#fff;--good:#14532d}
*{box-sizing:border-box}
body{margin:0;font:17px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:var(--ink);background:var(--paper)}
a{color:#9a3412}
header{display:flex;flex-wrap:wrap;gap:12px 28px;align-items:baseline;padding:16px 22px;background:#1c1915;color:#f7f3ec}
.logo{font-weight:700;font-size:22px;color:#f7f3ec;text-decoration:none;letter-spacing:-.02em}
.logo span{color:#fdba74}
nav{display:flex;flex-wrap:wrap;gap:14px}
nav a{color:#f7f3ec;text-decoration:none;font:15px/1.2 system-ui,sans-serif}
main{max-width:1040px;margin:0 auto;padding:22px}
h1{font-size:34px;line-height:1.15;margin:0 0 8px}
h2{font-size:24px;margin:28px 0 10px}
.sub,.meta{color:var(--muted);font:15px/1.45 system-ui,sans-serif}
.crumbs{font:13px/1.4 system-ui,sans-serif;color:var(--muted);margin:0 0 8px}
.crumbs a{color:var(--muted)}
.lead-offer{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px 16px;margin:0 0 16px;position:sticky;top:0;z-index:20;box-shadow:0 2px 12px rgba(28,25,21,.08)}
.lead-offer .btn{max-width:360px}
.price{font-size:28px;font-weight:700}
.was{color:var(--muted);text-decoration:line-through;margin-left:8px;font-size:18px}
.badge{display:inline-block;background:#ffedd5;color:#9a3412;border-radius:999px;padding:2px 8px;font:13px system-ui,sans-serif;margin-left:8px}
.btn{display:inline-block;background:var(--accent);color:var(--accent-ink);text-decoration:none;font:700 16px/1.2 system-ui,sans-serif;padding:12px 16px;border-radius:10px;margin-top:8px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px;display:flex;flex-direction:column}
.card img{width:100%;aspect-ratio:1/1;height:auto;object-fit:contain;background:#fff;border-radius:10px;display:block}
.hero img{width:min(100%,320px);aspect-ratio:1/1;height:auto;object-fit:contain;background:#fff;border-radius:10px;display:block}
.card .nm{font-weight:700;margin-top:8px}
.card .nm a{color:inherit;text-decoration:none}
.hero{display:flex;gap:18px;flex-wrap:wrap;background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px}
.specs{flex:1;min-width:240px}
table{width:100%;border-collapse:collapse;font:15px/1.4 system-ui,sans-serif}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
.scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}
table.prices{border-collapse:separate;border-spacing:0}
table.prices th.photo,table.prices td.photo{position:sticky;left:0;width:84px;background:var(--paper);z-index:1;vertical-align:top}
table.prices img.thumb{width:72px;height:72px;max-width:72px;object-fit:contain;background:#fff;border-radius:8px;display:block}
table.prices .btn{white-space:nowrap;margin-top:4px}
.box{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px 16px;margin:16px 0}
.chips{display:flex;flex-wrap:wrap;gap:8px}
.chips a{background:#fff;border:1px solid var(--line);border-radius:999px;padding:6px 10px;text-decoration:none;font:14px system-ui,sans-serif}
footer{padding:22px;color:#d6d3d1;background:#1c1915;font:14px/1.5 system-ui,sans-serif}
footer a{color:#fdba74}
.note{font:14px/1.45 system-ui,sans-serif;color:var(--muted)}
@media(max-width:640px){
 h1{font-size:26px}header{padding:12px}.lead-offer{padding:10px 12px}th,td{padding:8px 8px}
 .scroll{overflow:visible}
 table.prices thead{display:none}
 table.prices,table.prices tbody,table.prices tr{display:block;width:100%}
 table.prices tr{background:#fff;border:1px solid var(--line);border-radius:14px;margin:0 0 12px;padding:12px}
 table.prices td{display:grid;grid-template-columns:7.25rem minmax(0,1fr);gap:8px;align-items:center;border:0;padding:5px 0;width:auto}
 table.prices td::before{content:attr(data-label);font-weight:700;color:var(--muted)}
 table.prices td.photo{display:block;position:static;width:auto;background:transparent;padding:0 0 8px}
 table.prices td.photo::before{content:none}
 table.prices img.thumb{width:72px;height:72px;max-width:72px}
 table.prices .btn{white-space:normal}
}
"""


def page(path, title, desc, body, jsonld=None, index=True, lastmod=None, canonical=None):
    url = absolute(path.replace("/index.html", "").replace("index.html", ""))
    if path.endswith("index.html") and path != "index.html":
        url = absolute(path[: -len("index.html")])
    elif path == "index.html":
        url = absolute("")
    ld = "".join(
        f'<script type="application/ld+json">{json.dumps(block, ensure_ascii=False)}</script>'
        for block in (jsonld or [])
    )
    robots = "" if index else '<meta name="robots" content="noindex">'
    canon = canonical or url
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="fo-verify" content="385ed1aa-3432-4d4c-9e06-0f27b689e9b7" />
{robots}<title>{e(title)}</title><meta name="description" content="{e(desc)}">
<link rel="canonical" href="{e(canon)}"><link rel="stylesheet" href="{e(href('style.css')[:-1] if False else PREFIX + '/style.css')}">
<meta property="og:type" content="website"><meta property="og:site_name" content="{e(NAME)}">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(url)}">{ld}</head><body>
<header><a class="logo" href="{href('')}">Outerwear<span>Deals</span>Daily</a>
<nav><a href="{href('')}">Deals</a><a href="{href('jackets')}">Jackets</a><a href="{href('boots')}">Boots</a>
<a href="{href('best')}">Best of</a><a href="{href('gifts')}">Gifts</a><a href="{href('brands')}">Brands</a></nav></header>
<main>{body}</main>
<footer><p><b>Affiliate disclosure:</b> {e(OWNER)} runs {NAME}. AUTER and The Jacket Maker buttons are Awin tracking links, and a purchase through them can earn a commission at no extra cost to you. Applications to Columbia, Sorel, Canada Goose, Hunter, Dr. Martens, Thursday Boot Company, and Frye on CJ are pending, so those buttons go to the merchant page with no tracking. <a href="{href('disclosure')}">Full disclosure</a>.</p>
<p>Each price was read from that product's merchant page. Where no number was on the page, or the reading is older than 72 hours, the button says Check today's price. We do not invent prices, ratings, or test scores.</p>
<p id="prices-checked">Prices checked {e(checked_phrase())}.</p>
<p>© {CHECKED[:4]} {NAME} · <a href="{href('about')}">About</a> · <a href="{href('privacy')}">Privacy</a> · <a href="{href('sitemap.xml')[:-1] if False else PREFIX + '/sitemap.xml'}">Sitemap</a></p>
</footer></body></html>"""
    # stylesheet and sitemap links should not grow a trailing slash from href()
    doc = doc.replace(PREFIX + "/style.css", (PREFIX + "/style.css") if PREFIX else "/style.css")
    fp = OUT / path
    fp.parent.mkdir(parents=True, exist_ok=True)
    fp.write_text(doc)
    if index:
        loc = url if path != "index.html" else absolute("")
        PAGES.append(loc)
        PAGE_LASTMOD[loc] = lastmod or CONTENT_UPDATED


def crumbs(items):
    bits = [f'<a href="{href("")}">Home</a>']
    for label, path in items[:-1]:
        bits.append(f'<a href="{href(path)}">{e(label)}</a>')
    bits.append(f'<span aria-current="page">{e(items[-1][0])}</span>')
    return '<nav class="crumbs" aria-label="Breadcrumb">' + '<span class="sep"> / </span>'.join(bits) + "</nav>"


def lead(product, pagetype, pageslug):
    if show_price(product):
        was = compare(product)
        was_html = f'<span class="was">{money(was)}</span>' if was else ""
        save = ""
        if was:
            off = round((1 - product["price"] / was) * 100)
            save = f'<span class="badge">-{off}% vs listed original</span>'
        price_html = f'<span class="price">{money(product["price"])}</span>{was_html}{save}'
        when = f"Checked {checked_phrase(checked_on(product))}"
    else:
        price_html = '<span class="price">Check today\'s price</span>'
        when = absent_price_line(product)
    stock = ""
    if product.get("in_stock") is False:
        stock = '<p class="meta">The product page said out of stock on the day we read it.</p>'
    high = product.get("price_high")
    span = ""
    if show_price(product) and isinstance(high, (int, float)) and not isinstance(high, bool) and high > product["price"]:
        span = f"Lowest price on the page. Some sizes list {money(high)}"
        high_was = product.get("compare_high")
        if isinstance(high_was, (int, float)) and not isinstance(high_was, bool) and high_was > high:
            span += f", with {money(high_was)} shown as the original on those sizes"
        span = f'<p class="meta">{span}.</p>'
    return (
        f'<div class="lead-offer"><p class="meta">{e(when)}</p>'
        f'<p class="lead-name"><b>{e(product["name"])}</b></p>'
        f'<p class="lead-price">{price_html} <span class="meta">at {e(merchant(product)["name"])}</span></p>'
        f"{span}{stock}{button(product, pagetype, pageslug, 'cta')}</div>"
    )


def card(product, pagetype, pageslug):
    photo = img_tag(product)
    if not photo:
        return ""
    price = money(product["price"]) if show_price(product) else "Check today's price"
    was = compare(product) if show_price(product) else None
    was_html = f'<span class="was">{money(was)}</span>' if was else ""
    return (
        f'<article class="card">{photo}'
        f'<div class="meta">{e(product["brand"])}</div>'
        f'<div class="nm"><a href="{href(deal_path(product))}">{e(product["name"])}</a></div>'
        f'<div><span class="price" style="font-size:20px">{price}</span>{was_html}</div>'
        f'{button(product, pagetype, pageslug, "grid")}</article>'
    )


def related(product, limit=4):
    rows = [
        other for other in PRODUCTS.values()
        if other["slug"] != product["slug"] and (
            other["brand"] == product["brand"] or other["family"] == product["family"]
        )
    ]
    rows.sort(key=lambda row: (row.get("in_stock") is False, row["family"] != product["family"], row["brand"] != product["brand"], row["name"]))
    return rows[:limit]


def product_ld(product):
    data = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": product["name"],
        "brand": {"@type": "Brand", "name": product["brand"]},
        "description": product["summary"],
        "url": absolute(deal_path(product)),
    }
    src = image_src(product)
    if src:
        data["image"] = SITE_URL + src
    if product.get("style"):
        data["sku"] = product["style"]
    if show_price(product):
        offer = {
            "@type": "Offer",
            "price": f"{product['price']:.2f}",
            "priceCurrency": "USD",
            "url": product["url"],
            "seller": {"@type": "Organization", "name": merchant(product)["name"]},
            "validFrom": date_of(product.get("price_checked")) or CONTENT_UPDATED,
        }
        if product.get("in_stock") is False:
            offer["availability"] = "https://schema.org/OutOfStock"
        data["offers"] = offer
    return data


def faq_ld(pairs):
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
            for q, a in pairs
        ],
    }


def faq_html(pairs):
    blocks = "".join(f"<h3>{e(q)}</h3><p>{e(a)}</p>" for q, a in pairs)
    return f'<section class="box"><h2 style="margin-top:0">Questions</h2>{blocks}</section>'


def deal_faqs(product):
    if show_price(product):
        was = compare(product)
        price_a = f"On {checked_phrase(checked_on(product))}, {merchant(product)['name']} listed {product['name']} at {money(product['price'])}."
        if was:
            price_a += f" The same page showed {money(was)} as the original price."
        if product.get("in_stock") is False:
            price_a += " The page also said the item was out of stock."
        high = product.get("price_high")
        if isinstance(high, (int, float)) and not isinstance(high, bool) and high > product["price"]:
            price_a += f" Some sizes on that page list {money(high)}."
    else:
        price_a = absent_price_line(product) + ". Use Check today's price to see the live page."
    spec_bits = "; ".join(f"{label}: {value}" for label, value in visible_specs(product)[:4])
    row = merchant(product)
    if row.get("network") == "awin" and row.get("tracked"):
        tracking = "This Awin program is approved, so the button is an Awin tracking link. The product page address is carried inside that link."
    elif not row.get("deep_link"):
        tracking = "A CJ deep link is not turned on yet, so the URL has no tracking parameters."
    else:
        tracking = "The merchant program is approved, so the button uses the deep link in the central link file."
    return [
        (f"What does {product['name']} cost?", price_a),
        (
            f"Where does the buy button go?",
            f"It goes to the {row['name']} product page. " + tracking,
        ),
        (
            f"What does the manufacturer say about {product['name']}?",
            visible_summary(product) + (f" Details from that page: {spec_bits}." if spec_bits else ""),
        ),
    ]


def render_deal(product):
    path = deal_path(product) + "/index.html"
    use_slug = product["slug"]
    others = related(product)
    spec_rows = "".join(f"<tr><td>{e(label)}</td><td>{e(value)}</td></tr>" for label, value in visible_specs(product))
    price_row = ""
    if show_price(product):
        was = compare(product)
        was_cell = money(was) if was else "—"
        price_row = (
            "<h2>Price on the merchant page</h2><table><thead><tr><th>Retailer</th><th>Price</th><th>Original on that page</th><th>Read</th></tr></thead><tbody>"
            f"<tr><td>{text_link(product, 'deal', use_slug, 'table')}</td><td><b>{money(product['price'])}</b></td>"
            f"<td>{was_cell}</td><td class='meta'>Checked {e(checked_phrase(checked_on(product)))}</td></tr></tbody></table>"
            "<p class='note'>Original means a compare-at price printed on the same product page. It is not a price we measured somewhere else.</p>"
        )
    else:
        price_row = f"<p class='note'>{e(absent_price_line(product))}. The button opens that page.</p>"
    faqs = deal_faqs(product)
    also = ""
    if others:
        cards = "".join(card(row, "deal", use_slug) for row in others)
        if cards:
            also = '<h2>Also popular</h2><div class="grid">' + cards + "</div>"
    guides = guide_links_for(product)
    guide_html = ""
    if guides:
        guide_html = '<div class="chips">' + "".join(f'<a href="{href(path)}">{e(label)}</a>' for path, label in guides) + "</div>"
    if show_price(product):
        title = f"{product['name']}: {money(product['price'])}"
        desc = f"{product['name']} was {money(product['price'])} at {merchant(product)['name']} on {checked_phrase(checked_on(product))}. {visible_summary(product)}"
    else:
        title = f"{product['name']}: check today's price"
        desc = f"{product['name']} at {merchant(product)['name']}. {absent_price_line(product)}. {visible_summary(product)}"
    title = title[:70]
    desc = desc[:160]
    body = (
        crumbs([(product["name"], deal_path(product))])
        + f"<h1>{e(product['name'])}</h1>"
        + lead(product, "deal", use_slug)
        + f'<div class="hero">{img_tag(product, eager=True)}<div class="specs"><h2 style="margin-top:0">From the manufacturer page</h2>'
        + f"<table>{spec_rows}</table></div></div>"
        + price_row
        + f"<p>{e(visible_summary(product))}</p>"
        + guide_html
        + faq_html(faqs)
        + also
    )
    page(path, title, desc, body, [product_ld(product), faq_ld(faqs)], index=True, lastmod=hub_lastmod([product]))


GUIDE_INDEX = []


def add_guide(path, title, desc, intro, slugs, faqs, extra=""):
    rows = [PRODUCTS[slug] for slug in slugs if slug in PRODUCTS]
    rows.sort(key=lambda row: row.get("in_stock") is False)
    featured = next((row for row in rows if for_sale(row)), None)
    pagetype = path.split("/")[0]
    pageslug = path.strip("/").split("/")[-1]
    body = (
        crumbs([(title, path)])
        + f"<h1>{e(title)}</h1><p class='sub'>{e(intro)}</p>"
        + (lead(featured, pagetype, pageslug) if featured else "")
        + extra
        + '<div class="grid">' + "".join(card(row, pagetype, pageslug) for row in rows) + "</div>"
        + faq_html(faqs)
    )
    page(path.strip("/") + "/index.html", title, desc, body, [faq_ld(faqs)] if faqs else None, lastmod=hub_lastmod(rows))
    GUIDE_INDEX.append((path, title))


def guide_links_for(product):
    found = []
    for path, title, slugs in GUIDE_MEMBERSHIP:
        if product["slug"] in slugs:
            found.append((path, title))
    return found[:6]


def comparison_note():
    return (
        '<section class="box"><h2 style="margin-top:0">Names people also compare</h2>'
        "<p>Patagonia's Down Sweater and Better Sweater, The North Face 1996 Retro Nuptse, and UGG boots come up in the same searches. "
        "This site does not have an approved program for those brands, so they are named here without a buy link and without a price.</p></section>"
    )


def shown_money(product):
    if show_price(product):
        return money(product["price"])
    return None


def vs_page():
    caribou = PRODUCTS["sorel-womens-caribou"]
    joan = PRODUCTS["sorel-joan-of-arctic"]
    path = "vs/sorel-caribou-vs-joan-of-arctic"
    caribou_price = shown_money(caribou)
    joan_price = shown_money(joan)
    if caribou_price and joan_price:
        cost_answer = (
            f"On {checked_phrase(CHECKED)}, Sorel listed the women's Caribou at {caribou_price} "
            f"and the Joan of Arctic at {joan_price}."
        )
        desc = f"Women's Caribou was {caribou_price} and Joan of Arctic was {joan_price} on Sorel's pages on {checked_phrase(CHECKED)}."
        sub = f"Prices and construction notes from the two Sorel product pages on {checked_phrase(CHECKED)}. No lab test is added here."
    else:
        cost_answer = "Sorel's pages did not show a price we can print. Each column links to that boot."
        desc = "Women's Caribou and Joan of Arctic. Prices are printed only when Sorel's pages showed them."
        sub = "Construction notes from the two Sorel product pages. No price is printed unless Sorel's page showed one. No lab test is added here."
    faqs = [
        ("Which costs less, the women's Caribou or the Joan of Arctic?", cost_answer),
        (
            "Does either page say which boot is warmer?",
            "No. Both pages describe waterproof construction and a removable 9 mm lining. This site does not add a warmth score.",
        ),
    ]
    rows = "".join(
        f"<tr><td>{e(label)}</td><td>{e(a)}</td><td>{e(b)}</td></tr>"
        for label, a, b in [
            ("Price on the page", caribou_price or "Check today's price", joan_price or "Check today's price"),
            ("Upper", "Waterproof nubuck leather", "Waterproof suede with a faux-fur cuff"),
            ("Lining", "Removable 9 mm", "Removable 9 mm"),
            ("Laces", "Not waterproof, per Sorel", "Not waterproof, per Sorel"),
        ]
    )
    extra = (
        "<table><thead><tr><th></th><th>Women's Caribou</th><th>Joan of Arctic</th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
        f"<p>{button(caribou, 'vs', 'sorel-caribou-vs-joan-of-arctic', 'cta')} "
        f"{button(joan, 'vs', 'sorel-caribou-vs-joan-of-arctic', 'also')}</p>"
    )
    # lead() already prints a button; keep the table as the comparison and use a normal guide.
    title = "Sorel Caribou vs Joan of Arctic"
    body = (
        crumbs([(title, path)])
        + f"<h1>{e(title)}</h1><p class='sub'>{e(sub)}</p>"
        + lead(caribou, "vs", "sorel-caribou-vs-joan-of-arctic")
        + extra
        + '<div class="grid">' + card(caribou, "vs", "sorel-caribou-vs-joan-of-arctic") + card(joan, "vs", "sorel-caribou-vs-joan-of-arctic") + "</div>"
        + faq_html(faqs)
    )
    page(path + "/index.html", title, desc, body, [faq_ld(faqs)], lastmod=hub_lastmod([caribou, joan]))
    GUIDE_INDEX.append((path, title))

    boot = PRODUCTS["drmartens-1460"]
    jadon = PRODUCTS["drmartens-jadon"]
    path = "vs/dr-martens-1460-vs-jadon"
    boot_price = shown_money(boot)
    jadon_price = shown_money(jadon)
    if boot_price and jadon_price:
        diff_answer = (
            f"On {checked_phrase(CHECKED)}, Dr. Martens listed the 1460 Smooth at {boot_price} "
            f"and the Jadon platform at {jadon_price}."
        )
        desc = f"The 1460 was {boot_price} and the Jadon was {jadon_price} on the Dr. Martens pages on {checked_phrase(CHECKED)}."
    else:
        diff_answer = "The Dr. Martens pages did not show a price we can print. Each deal page links to the boot."
        desc = "The 1460 and the Jadon. Prices are printed only when the Dr. Martens pages showed them."
    faqs = [
        ("What is the price difference between the 1460 and the Jadon?", diff_answer),
        (
            "How does Dr. Martens describe the Jadon versus the 1460?",
            "The 1460 page describes the original 8-eye lace-up with a PVC sole. The Jadon page describes a platform sole and an inside zip. This page does not rank them.",
        ),
    ]
    rows = "".join(
        f"<tr><td>{e(label)}</td><td>{e(a)}</td><td>{e(b)}</td></tr>"
        for label, a, b in [
            ("Price on the page", boot_price or "Check today's price", jadon_price or "Check today's price"),
            ("Style number", boot["style"], jadon["style"]),
            ("Sole, in the brand's words", "100% PVC", "Platform sole with yellow welt stitching"),
            ("Closure", "Lace-up, 8-eye", "Inside zip"),
        ]
    )
    title = "Dr. Martens 1460 vs Jadon"
    body = (
        crumbs([(title, path)])
        + f"<h1>{e(title)}</h1><p class='sub'>Side-by-side notes from the two Dr. Martens product pages. Not a wear test.</p>"
        + lead(boot, "vs", "dr-martens-1460-vs-jadon")
        + f"<table><thead><tr><th></th><th>1460</th><th>Jadon</th></tr></thead><tbody>{rows}</tbody></table>"
        + '<div class="grid">' + card(boot, "vs", "dr-martens-1460-vs-jadon") + card(jadon, "vs", "dr-martens-1460-vs-jadon") + "</div>"
        + faq_html(faqs)
    )
    page(path + "/index.html", title, desc, body, [faq_ld(faqs)], lastmod=hub_lastmod([boot, jadon]))
    GUIDE_INDEX.append((path, title))


def by_slugs(slugs):
    return [slug for slug in slugs if slug in PRODUCTS]


def all_slugs(**pred):
    rows = []
    for slug, product in PRODUCTS.items():
        if all(product.get(key) == value for key, value in pred.items()):
            rows.append(slug)
    return rows


def under_200_jackets():
    slugs = []
    for slug, product in PRODUCTS.items():
        if product["category"] == "jacket" and show_price(product) and product["price"] < 200:
            slugs.append(slug)
    slugs.sort(key=lambda slug: PRODUCTS[slug]["price"])
    return slugs


def with_price(slugs):
    known = [slug for slug in slugs if show_price(PRODUCTS[slug])]
    unknown = [slug for slug in slugs if not show_price(PRODUCTS[slug])]
    known.sort(key=lambda slug: PRODUCTS[slug]["price"])
    return known + unknown


def build_guides():
    jackets_under = under_200_jackets()
    mens_boots = with_price([
        slug for slug, product in PRODUCTS.items()
        if product["category"] == "boot" and product["gender"] in ("men", "unisex")
    ])
    womens_boots = with_price([
        slug for slug, product in PRODUCTS.items()
        if product["category"] == "boot" and product["gender"] in ("women", "unisex")
    ])
    rain_boots = with_price([
        slug for slug, product in PRODUCTS.items() if product["family"] == "rain-boot"
    ])
    waterproof = with_price([
        "sorel-womens-caribou", "sorel-mens-caribou", "sorel-joan-of-arctic", "sorel-out-n-about-iv",
        "hunter-womens-original-tall", "hunter-mens-original-tall", "hunter-womens-original-short", "hunter-mens-original-short",
        "columbia-womens-ice-maiden-ii", "columbia-womens-minx-mid-iii", "columbia-mens-bugaboot-celsius",
        "columbia-mens-newton-ridge-plus-ii", "columbia-womens-newton-ridge-plus-ii",
        "xtratuf-mens-legacy-15", "xtratuf-womens-legacy-15", "xtratuf-mens-ankle-deck", "xtratuf-womens-ankle-deck",
        "muck-mens-arctic-sport-tall", "muck-womens-arctic-sport-ii-tall",
    ])
    alternatives = [
        "columbia-mens-bugaboo-ii", "columbia-womens-bugaboo-iv", "columbia-mens-whirlibird-v",
        "columbia-womens-whirlibird-v", "columbia-mens-powder-lite-ii", "columbia-womens-powder-lite-ii",
        "columbia-mens-puffect-iv", "columbia-womens-puffect-ii",
    ]
    warmest = [
        "canada-goose-mens-expedition-parka", "canada-goose-womens-expedition-parka",
        "canada-goose-langford-parka", "canada-goose-crofton-puffer",
        "canada-goose-shelburne-parka", "canada-goose-mens-chilliwack-bomber",
        "canada-goose-womens-chilliwack-bomber",
    ]
    jackets = [slug for slug, product in PRODUCTS.items() if product["category"] == "jacket"]
    him = [slug for slug, product in PRODUCTS.items() if product["gender"] in ("men", "unisex")]
    her = [slug for slug, product in PRODUCTS.items() if product["gender"] in ("women", "unisex")]
    leather = with_price([
        slug for slug, product in PRODUCTS.items() if product.get("family") == "leather"
    ])
    global GUIDE_MEMBERSHIP
    GUIDE_MEMBERSHIP = [
        ("best/winter-coats-under-200", "Best winter coats under $200", jackets_under),
        ("best/mens-winter-boots", "Best men's winter boots", mens_boots),
        ("best/womens-winter-boots", "Best women's winter boots", womens_boots),
        ("best/rain-boots", "Best rain boots", rain_boots),
        ("best/canada-goose-alternatives", "Canada Goose alternatives", alternatives),
        ("best/waterproof-boots", "Best waterproof boots", waterproof),
        ("best/warmest-parkas", "Warmest parkas", warmest),
        ("best/leather-jackets", "Leather jackets", leather),
        ("gifts/christmas-gifts-for-him", "Christmas gifts for him", him),
        ("gifts/christmas-gifts-for-her", "Christmas gifts for her", her),
        ("gifts/for-him", "Gifts for him", him),
        ("gifts/for-her", "Gifts for her", her),
        ("gifts/winter-boots", "Winter boot gifts", mens_boots + [s for s in womens_boots if s not in mens_boots]),
        ("gifts/rain-boots", "Rain boot gifts", rain_boots),
    ]
    winter_note = (
        "<p class='note'>A jacket is on this list only when its own page showed a price under $200. "
        f"<a href='{href('brands/auter')}'>AUTER</a> · "
        f"<a href='{href('brands/the-jacket-maker')}'>The Jacket Maker</a> · "
        f"<a href='{href('best/leather-jackets')}'>Leather jackets</a> · "
        f"<a href='{href('jackets')}'>All jackets</a>.</p>"
    )
    add_guide(
        "best/winter-coats-under-200",
        "Winter coats under $200",
        f"Jackets on this site whose merchant page listed a price under $200 on {checked_phrase(CHECKED)}.",
        "Only jackets with a price we read on the merchant page, and only when that price was under $200. Canada Goose parkas are not in this list.",
        jackets_under,
        [("How is this list chosen?", "A jacket is included when its own product page showed a price under $200 on the day we read it. Missing prices are left off, not guessed.")],
        extra=winter_note,
    )
    add_guide(
        "best/mens-winter-boots",
        "Men's winter boots",
        "Men's and unisex boots we track, with the price from each merchant page when one was printed.",
        "These are famous men's and unisex boots from the merchants we link. The order with a price is low to high. That is not a warmth ranking.",
        mens_boots,
        [("Are these ranked by warmth?", "No. Where a price was on the page, the cards run from the lower price to the higher price. Boots with no recorded price follow them.")],
    )
    add_guide(
        "best/womens-winter-boots",
        "Women's winter boots",
        "Women's and unisex boots we track, with merchant prices when the page showed one.",
        "Famous women's and unisex boots from the merchants on this site. A lower price is not a claim that the boot is better.",
        womens_boots,
        [("Why are some Dr. Martens on a women's list?", "The 1460, 2976, Jadon, and 1461 pages are the classic unisex styles, so they also appear on the men's list.")],
    )
    add_guide(
        "best/rain-boots",
        "Rain boots",
        "Hunter Original rain boots and Xtratuf Legacy deck boots, with the prices on their product pages.",
        "Hunter calls the Original a waterproof rubber rain boot. Xtratuf calls the Legacy and Ankle Deck boots 100% waterproof on their pages.",
        rain_boots,
        [("Are Thursday boots in this rain list?", "No. Thursday's pages we used describe welt construction, not a waterproof rain boot, so they are not in this list.")],
    )
    add_guide(
        "best/canada-goose-alternatives",
        "Canada Goose alternatives",
        "Columbia jackets people shop when they are not buying a Canada Goose parka, with prices only where Columbia printed one.",
        "These Columbia jackets are different products at different prices. They are not copies of a Canada Goose parka, and this page does not claim they are as warm.",
        alternatives,
        [("Is a Columbia jacket the same as a Canada Goose parka?", "No. The construction, fill, and prices are different. Compare the spec tables on each deal page, which quote the brand's own page.")],
        extra=comparison_note(),
    )
    add_guide(
        "best/waterproof-boots",
        "Waterproof boots",
        "Boots whose merchant page describes waterproof construction, with prices when the page showed one.",
        "A boot is here only when the manufacturer page we read describes it as waterproof or seam-sealed waterproof. Dress boots that do not say that are left off.",
        waterproof,
        [("Did you test these for leaks?", "No. The waterproof line is the manufacturer's wording from the product page, not a test run by this site.")],
        extra=comparison_note(),
    )
    warm_extra = (
        '<section class="box"><h2 style="margin-top:0">How this page is ordered</h2>'
        "<p>Canada Goose prints its own temperature line and TEI label on several of these pages. "
        "The Expedition pages say -22°F and below, TEI 5. Langford and the Crofton EnduraLuxe Puffer say 5°F to -13°F, TEI 4. "
        "Shelburne and the men's Chilliwack say 14°F to -4°F, TEI 3. "
        "The women's Chilliwack price is listed, without a temperature line, because that line was not read on the women's page. "
        "These are the brand's labels, not an independent lab result.</p>"
        "<p>AUTER's hooded puffer parka and wool coats are on this site. Those pages did not print a temperature line, so they are not placed in the order above. "
        f"<a href='{href('brands/auter')}'>AUTER coats</a>.</p></section>"
        + comparison_note()
    )
    add_guide(
        "best/warmest-parkas",
        "Warmest parkas",
        "Canada Goose parkas ordered by the temperature line printed on the brand's own page.",
        "Ordered using Canada Goose's own temperature guidance where that page printed one. This is not a warmth test by OuterwearDealsDaily.",
        warmest,
        [("What does TEI mean here?", "It is the label Canada Goose prints on the product page. This site does not translate it into a score of our own.")],
        extra=warm_extra,
    )
    add_guide(
        "best/leather-jackets",
        "Leather jackets",
        "Leather jackets from AUTER and The Jacket Maker, with the price printed on each product page.",
        "Leather styles whose product pages we read. This is not a quality ranking. AUTER pages listed one price. The Jacket Maker pages list a higher price on some sizes; the card shows the lowest current price.",
        leather,
        [("Where do the specs come from?", "Each deal page repeats the shell, lining, and closure lines from that product page. This site does not add a leather grade of its own.")],
    )
    add_guide(
        "gifts/christmas-gifts-for-him",
        "Christmas gifts for him",
        "Men's and unisex jackets and boots, with a buy button on each model page.",
        "A gift shortlist of the men's and unisex models on this site. Open a deal page for the price and the manufacturer specs.",
        him,
        [("Do you ship the gift?", "No. The button goes to the brand's own product page, where you check size and shipping.")],
    )
    add_guide(
        "gifts/christmas-gifts-for-her",
        "Christmas gifts for her",
        "Women's and unisex jackets and boots to check before buying.",
        "Women's and unisex models from the brands we link. Prices are printed only when the product page showed one.",
        her,
        [("Which boots are under $200?", "A card shows a number only when the brand's page showed one on the check date.")],
    )
    add_guide(
        "gifts/for-him",
        "Gifts for him",
        "The same men's and unisex shortlist as the Christmas page, for people shopping outside that season.",
        "Men's and unisex jackets and boots. Each card links to a single-product deal page.",
        him,
        [("Is this different from the Christmas list?", "It uses the same products. The Christmas page is the seasonal URL people search.")],
    )
    add_guide(
        "gifts/for-her",
        "Gifts for her",
        "Women's and unisex jackets and boots on single-product pages.",
        "Women's and unisex models. AUTER and The Jacket Maker buttons are Awin links. Other buttons stay on the plain merchant URL until that program is approved.",
        her,
        [("Can I see rain boots only?", "Yes. The rain boot gift page lists Hunter and Xtratuf.")],
    )
    add_guide(
        "gifts/winter-boots",
        "Winter boot gifts",
        "Winter and hiking boots we track, for gift shopping.",
        "Boots rather than jackets. Rain-specific Hunter and Xtratuf pages are on the rain boot gift page.",
        [slug for slug in (mens_boots + womens_boots) if PRODUCTS[slug]["family"] != "rain-boot"],
        [("Are dress boots included?", "Yes. Dr. Martens, Thursday, and Frye are boots people give as gifts, so they are on this list. Their pages do not claim a winter temperature rating.")],
    )
    hunter_tall = PRODUCTS["hunter-womens-original-tall"]
    if show_price(hunter_tall):
        hunter_tall_line = (
            f"The women's Original Tall in black was {money(hunter_tall['price'])} on "
            f"{checked_phrase(hunter_tall.get('price_checked'))}."
        )
    else:
        hunter_tall_line = "The women's Original Tall is the knee-height black boot. Its deal page prints a price only when Hunter's page showed one."
    add_guide(
        "gifts/rain-boots",
        "Rain boot gifts",
        "Hunter Original and Xtratuf Legacy boots with the price from each product page.",
        "Rain and deck boots. A price is shown only when the merchant page showed one on the check date.",
        rain_boots,
        [("Which Hunter is the tall women's boot?", hunter_tall_line)],
    )
    # index pages for best and gifts
    best_links = "".join(f'<a href="{href(path)}">{e(title)}</a>' for path, title in GUIDE_INDEX if path.startswith("best/") or path.startswith("vs/"))
    gift_links = "".join(f'<a href="{href(path)}">{e(title)}</a>' for path, title in GUIDE_INDEX if path.startswith("gifts/"))
    page(
        "best/index.html",
        "Best jackets and boots",
        "Roundups of winter coats, parkas, rain boots, and waterproof boots, using merchant prices only.",
        f"<h1>Best of</h1><p class='sub'>Roundups built from the deal pages. A list never adds a price that was not on the product page.</p><div class='chips'>{best_links}</div>",
        lastmod=hub_lastmod(list(PRODUCTS.values())),
    )
    page(
        "gifts/index.html",
        GIFT_TITLE,
        "Holiday gift lists for coats, jackets, and boots in December 2026.",
        f"<h1>Holiday gifts</h1><p class='sub'>Lists for him, her, winter boots, and rain boots. A price is printed on the model page only when the brand's page showed one.</p>"
        f"<p class='meta'>Prices checked {e(checked_phrase())}.</p><div class='chips'>{gift_links}</div>",
        lastmod=hub_lastmod(list(PRODUCTS.values())),
    )


BF_PATH = "black-friday-outerwear-boot-deals"


def render_black_friday():
    """Keep the old seasonal URLs as dated archives. Canonical points at the evergreen hub."""

    def archive(path, title, desc, canonical_path, intro, rows, note):
        rows = sorted(rows, key=lambda p: (not show_price(p), p.get("in_stock") is False, p["name"]))
        pageslug = path.strip("/").split("/")[-1]
        body = (
            crumbs([(title, path)])
            + f"<h1>{e(title)}</h1>"
            + f"<p class='sub'>{e(intro)}</p>"
            + f"<p class='meta'>Prices checked {e(checked_phrase())}.</p>"
            + note
            + '<div class="grid">' + "".join(card(row, "archive", pageslug) for row in rows) + "</div>"
        )
        page(
            path.strip("/") + "/index.html",
            title,
            desc,
            body,
            lastmod=hub_lastmod(rows),
            canonical=absolute(canonical_path),
        )
        print(f"archive {path} items={len(rows)}")

    archive(
        BF_PATH,
        "Black Friday 2026 outerwear deals (archive)",
        "Archive of the November 2026 Black Friday outerwear roundup. Current December prices are on the winter coats, jackets and boots page.",
        "",
        "This address is the November 2026 Black Friday roundup, kept so older links still open. Black Friday 2026 was November 27. Cyber Monday was November 30. This page is not a current sale.",
        list(PRODUCTS.values()),
        f"<p>Current prices are on <a href='{href('')}'>winter coats, jackets and boots deals</a>. "
        f"The jacket list from that season is at <a href='{href(BF_JACKETS)}'>Black Friday 2026 jacket deals (archive)</a>.</p>",
    )
    jackets = [p for p in PRODUCTS.values() if p["category"] == "jacket"]
    archive(
        BF_JACKETS,
        "Black Friday 2026 jacket deals (archive)",
        "Archive of the November 2026 Black Friday jacket roundup. Current December jacket prices are on the winter coats and jackets page.",
        "jackets",
        "This address is the November 2026 jacket roundup, kept so older links still open. It is not a current sale.",
        jackets,
        f"<p>Current jackets are on <a href='{href('jackets')}'>winter coats and jackets deals</a>.</p>",
    )


def render_home():
    rows = list(PRODUCTS.values())
    fresh = [p for p in rows if show_price(p) and for_sale(p)]
    fresh.sort(key=lambda p: (p["price"], p["name"]))
    lead_product = next((p for p in fresh if p["slug"] == "columbia-mens-watertight-ii"), None)
    if lead_product is None and fresh:
        lead_product = fresh[0]
    if lead_product is None:
        lead_product = next((p for p in rows if for_sale(p)), rows[0])
    rest = [p for p in rows if p["slug"] != lead_product["slug"]]
    rest.sort(key=lambda p: (not show_price(p), p.get("in_stock") is False, p["price"] if show_price(p) else 10**9, p["name"]))
    gifts = (
        "<section class='box' id='holiday-gifts'><h2 style='margin-top:0'>Holiday gifts</h2>"
        "<p>December lists of coats, jackets, and boots. Open a list, then the model page. "
        "Size and shipping are on the brand's own site.</p>"
        f"<div class='chips'><a href='{href('gifts/christmas-gifts-for-him')}'>Gifts for him</a>"
        f"<a href='{href('gifts/christmas-gifts-for-her')}'>Gifts for her</a>"
        f"<a href='{href('gifts/winter-boots')}'>Winter boot gifts</a>"
        f"<a href='{href('gifts/rain-boots')}'>Rain boot gifts</a>"
        f"<a href='{href('gifts')}'>All gift lists</a></div></section>"
    )
    tracked = (
        "<section class='box' id='tracked-brands'><h2 style='margin-top:0'>AUTER and The Jacket Maker</h2>"
        "<p>These two programs are approved on Awin. Buttons on their pages are tracking links, and a purchase can earn this site a commission at no extra cost to you.</p>"
        f"<div class='chips'><a href='{href('brands/auter')}'>AUTER</a>"
        f"<a href='{href('brands/the-jacket-maker')}'>The Jacket Maker</a>"
        f"<a href='{href('best/leather-jackets')}'>Leather jackets</a>"
        f"<a href='{href('jackets')}'>Jackets and parkas</a></div></section>"
    )
    body = (
        f"<h1>{e(HOME_TITLE)}</h1>"
        "<p class='sub'>One page per coat, jacket, or boot. A price is printed only when that brand's page showed it.</p>"
        f"<p class='meta'>Prices checked {e(checked_phrase())}.</p>"
        + gifts
        + tracked
        + lead(lead_product, "home", "index")
        + '<div class="grid">' + "".join(card(p, "home", "index") for p in rest) + "</div>"
        + '<h2>Guides</h2><div class="chips">'
        + "".join(f'<a href="{href(path)}">{e(title)}</a>' for path, title in GUIDE_INDEX)
        + "</div>"
    )
    page(
        "index.html",
        HOME_TITLE,
        "Winter coats, jackets, and boots in December 2026. Prices come from each brand's product page on the check date. Gift lists for him and her are on this page.",
        body,
        lastmod=hub_lastmod(rows),
    )


def render_indexes():
    jackets = [p for p in PRODUCTS.values() if p["category"] == "jacket"]
    boots = [p for p in PRODUCTS.values() if p["category"] == "boot"]
    hubs = (
        ("jackets", JACKETS_TITLE, "Winter coats and jackets in December 2026. A price is shown only when the brand's page showed one.", jackets),
        ("boots", BOOTS_TITLE, "Winter boots in December 2026, including rain boots. A price is shown only when the brand's page showed one.", boots),
        ("men", "Men's winter coats, jackets and boots - December 2026", "Men's and unisex coats, jackets, and boots in December 2026.", [p for p in PRODUCTS.values() if p["gender"] in ("men", "unisex")]),
        ("women", "Women's winter coats, jackets and boots - December 2026", "Women's and unisex coats, jackets, and boots in December 2026.", [p for p in PRODUCTS.values() if p["gender"] in ("women", "unisex")]),
    )
    for path, title, desc, rows in hubs:
        rows = sorted(rows, key=lambda p: (not show_price(p), p.get("in_stock") is False, p["name"]))
        body = (
            f"<h1>{e(title)}</h1>"
            f"<p class='meta'>Prices checked {e(checked_phrase())}.</p>"
            + "<div class='grid'>" + "".join(card(p, path, "index") for p in rows) + "</div>"
        )
        page(path + "/index.html", title, desc, body, lastmod=hub_lastmod(rows))
    brands = {}
    for product in PRODUCTS.values():
        brands.setdefault(product["brand"], []).append(product)
    chips = "".join(
        f'<a href="{href("brands/" + re.sub(r"[^a-z0-9]+", "-", brand.lower()).strip("-"))}">{e(brand)}</a>'
        for brand in brands
    )
    page("brands/index.html", "Brands", "Jacket and boot brands on OuterwearDealsDaily.", f"<h1>Brands</h1><div class='chips'>{chips}</div>", lastmod=CONTENT_UPDATED)
    for brand, rows in brands.items():
        bslug = re.sub(r"[^a-z0-9]+", "-", brand.lower()).strip("-")
        rows = sorted(rows, key=lambda p: (not show_price(p), p.get("in_stock") is False, p["name"]))
        body = (
            f"<h1>{e(brand)}</h1>"
            f"<p class='meta'>Prices checked {e(checked_phrase())}.</p>"
            + "<div class='grid'>" + "".join(card(p, "brand", bslug) for p in rows) + "</div>"
        )
        page(f"brands/{bslug}/index.html", f"{brand} deals", f"{brand} models we track, with merchant links.", body, lastmod=hub_lastmod(rows))


def merchant_rate_line(row):
    rate = "rate not entered" if row["commission_pct"] is None else f"{row['commission_pct']}%"
    if row.get("network") == "awin" and row.get("tracked"):
        cookie = ""
        if row.get("cookie_days"):
            cookie = f", {row['cookie_days']}-day cookie"
        mid = row.get("awin_advertiser_id") or "missing"
        return (
            f"<li><b>{e(row['name'])}</b> — Awin advertiser {e(mid)}, publisher {e(links.AWIN_PUBLISHER_ID)}, "
            f"{e(rate)}{e(cookie)}. Status: {e(row['status'])}. Buy buttons on this site use an Awin tracking link.</li>"
        )
    cj = row.get("cj_advertiser_id") or "none on file"
    return f"<li><b>{e(row['name'])}</b> — CJ {e(cj)}, {e(rate)}. Status: {e(row['status'])}.</li>"


def render_static():
    rates = [merchant_rate_line(row) for row in MERCHANTS.values()]
    disclosure = (
        "<h1>Affiliate disclosure</h1>"
        f"<p>{e(OWNER)} publishes {NAME}. This site earns a commission via Awin when you buy through an AUTER or The Jacket Maker button. "
        "The commission is paid by the program, at no extra cost to you. Those buttons are Awin tracking links.</p>"
        "<p>Columbia, Sorel, Canada Goose, Hunter, Dr. Martens, Thursday Boot Company, and Frye are still pending on CJ. "
        "Until one of those programs is approved, its buttons stay the merchant's own product URL, with no click-tracking parameters.</p>"
        "<ul>" + "".join(rates) + "</ul>"
        "<p>Xtratuf and Muck are linked because the models are part of this niche. No affiliate program is on file for them. "
        "Patagonia, The North Face, and UGG are mentioned only as comparison names. They have no buy button and no price on this site.</p>"
        "<p>We do not link to Amazon, eBay, Walmart, Nordstrom Rack, or Sephora.</p>"
    )
    about = (
        "<h1>About</h1>"
        f"<p>{NAME} is a static deal site run by {e(OWNER)}. Each famous jacket or boot gets its own page: the price, when we have one, and a button above the photo, then the specs copied from the manufacturer page.</p>"
        "<p>The public site is https://outerweardealsdaily.com. Canonical URLs, the sitemap, and internal links use that origin with no path prefix.</p>"
        "<p>We are not Columbia, Sorel, Canada Goose, Hunter, Dr. Martens, Thursday Boot Company, Frye, Xtratuf, Muck, AUTER, The Jacket Maker, Patagonia, The North Face, or UGG.</p>"
    )
    privacy = (
        "<h1>Privacy</h1>"
        "<p>This is a static site. It has no account, no newsletter, and no form that stores your email. "
        "We do not sell personal information.</p>"
        "<p>GitHub Pages, which hosts the site, receives the usual request logs for a web server. "
        "When you use a product button, you leave this site for the merchant. "
        "AUTER and The Jacket Maker buttons go through Awin, which can set that network's cookie. "
        "Other buttons do not add tracking parameters while those CJ programs are still pending.</p>"
    )
    page("disclosure/index.html", "Affiliate disclosure", f"How {NAME} earns a commission via Awin on AUTER and The Jacket Maker, and which CJ programs are still pending.", disclosure)
    page("about/index.html", f"About {NAME}", f"{NAME} is run by {OWNER}.", about)
    page("privacy/index.html", "Privacy", f"Privacy notes for {NAME}.", privacy)
    page(
        "404.html",
        "Page not found",
        "That page is not on OuterwearDealsDaily.",
        f"<h1>Page not found</h1><p><a href='{href('')}'>Back to today's deals</a></p>",
        index=False,
    )


def publish_media():
    src_root = ROOT / "media"
    if not src_root.exists():
        return
    for path in src_root.rglob("*"):
        if not path.is_file():
            continue
        dest = OUT / path.relative_to(ROOT)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)


def write_feeds():
    publish_media()
    (OUT / "style.css").write_text(CSS)
    (OUT / ".nojekyll").write_text("")
    urls = []
    seen = set()
    for url in PAGES:
        if url in seen:
            continue
        seen.add(url)
        urls.append(url)
    urls.sort()
    body = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for url in urls:
        lastmod = PAGE_LASTMOD.get(url) or CONTENT_UPDATED
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", lastmod):
            raise SystemExit(f"sitemap lastmod is not a date: {url} {lastmod}")
        body.append(f"<url><loc>{e(url)}</loc><lastmod>{lastmod}</lastmod></url>")
    body.append("</urlset>")
    (OUT / "sitemap.xml").write_text("\n".join(body) + "\n")
    origin = absolute("")
    (OUT / "robots.txt").write_text(
        "User-agent: *\nAllow: /\nDisallow: /go/\nDisallow: /out/\nDisallow: /redirect/\nDisallow: /r/\n\n"
        f"Sitemap: {origin.rstrip('/')}/sitemap.xml\n"
    )
    (OUT / "llms.txt").write_text(
        f"# {NAME}\n\nOwned by {OWNER}. Static deal pages for jackets and boots.\n"
        "Prices are copied from merchant product pages. Missing prices are labeled Check today's price.\n"
        "AUTER and The Jacket Maker buy buttons are Awin links. Other merchant programs on this site are not approved.\n"
        "Do not treat comparison names (Patagonia, The North Face, UGG) as offers.\n"
        f"Sitemap: {origin.rstrip('/')}/sitemap.xml\n"
    )
    public = []
    for product in PRODUCTS.values():
        public.append({
            "slug": product["slug"],
            "name": product["name"],
            "merchant": merchant(product)["name"],
            "url": product["url"],
            "price": product["price"] if show_price(product) else None,
            "compare_at": product.get("compare_at") if show_price(product) and compare(product) else None,
            "price_checked": product["price_checked"],
            "in_stock": product["in_stock"],
            "page": absolute(deal_path(product)),
        })
    (OUT / "deals.json").write_text(json.dumps({"checked": CHECKED, "products": public}, indent=2) + "\n")


def assert_site():
    html_files = list(OUT.rglob("*.html"))
    deal_pages = [p for p in html_files if "/jacket/" in str(p) or "/boot/" in str(p)]
    if len(deal_pages) < 40:
        raise SystemExit(f"expected at least 40 deal pages, got {len(deal_pages)}")
    hrefs = []
    srcs = []
    blob_parts = []
    for path in html_files:
        text = path.read_text()
        blob_parts.append(text)
        hrefs.extend(re.findall(r'href="([^"]+)"', text))
        srcs.extend(re.findall(r'src="([^"]+)"', text))
    blob = "\n".join(blob_parts)
    awin_hrefs = []
    for href_value in hrefs + srcs:
        raw_href = html.unescape(href_value)
        low = raw_href.lower()
        if "awin1.com" in low:
            if href_value in srcs:
                raise SystemExit(f"awin url in an image src: {href_value}")
            awin_hrefs.append(raw_href)
            continue
        for banned in BANNED:
            if banned in low:
                raise SystemExit(f"banned host in output: {banned} in {href_value}")
        if "/go/" in low or low.startswith("go/"):
            raise SystemExit(f"redirect path in output: {href_value}")
        if href_value in srcs and (low.startswith("http:") or low.startswith("https:")):
            raise SystemExit(f"hotlinked image: {href_value}")
    tracked_awin = {}
    for product in PRODUCTS.values():
        row = merchant(product)
        if row.get("network") == "awin" and row.get("tracked"):
            tracked_awin[product["url"]] = str(row.get("awin_advertiser_id"))
    seen_awin_products = set()
    for href_value in awin_hrefs:
        match = AWIN_HREF.match(href_value)
        if not match:
            raise SystemExit(f"awin href does not match the deeplink format: {href_value}")
        mid, _clickref, ued = match.groups()
        product_url = urllib.parse.unquote(ued)
        if tracked_awin.get(product_url) != mid:
            raise SystemExit(f"awin href is not a tracked product: {href_value}")
        seen_awin_products.add(product_url)
        if links.safe_request_url(href_value) is not None:
            raise SystemExit("validator was willing to request an awin url")
    missing_awin = [url for url in tracked_awin if url not in seen_awin_products]
    if missing_awin:
        raise SystemExit(f"tracked product missing an awin href: {missing_awin[0]}")
    if "No photo from the merchant page" in blob or "Georgia" in (OUT / "style.css").read_text():
        raise SystemExit("grey photo box or serif body font is still in the site")
    for src_value in srcs:
        if src_value.startswith("/media/"):
            if not (OUT / src_value.lstrip("/")).is_file():
                raise SystemExit(f"missing local image: {src_value}")
    if "aggregateRating" in blob or "reviewCount" in blob:
        raise SystemExit("ratings leaked into schema")
    for tag in re.findall(r'<a class="btn"[^>]*>', blob):
        if 'rel="sponsored nofollow noopener"' not in tag:
            raise SystemExit("buy button missing rel sponsored nofollow noopener")
    for tag in re.findall(r'<a\b[^>]*href="https://www\.awin1\.com[^"]*"[^>]*>', blob):
        if 'rel="sponsored nofollow noopener"' not in tag:
            raise SystemExit("awin link missing rel sponsored nofollow noopener")
    for product in PRODUCTS.values():
        page_file = OUT / (deal_path(product) + "/index.html")
        text = page_file.read_text()
        lead_at = text.find("lead-offer")
        img_at = text.find("<img")
        if lead_at < 0:
            raise SystemExit(f"missing lead: {product['slug']}")
        if product.get("image"):
            if img_at < 0 or lead_at > img_at:
                raise SystemExit(f"price/button is not above the photo: {product['slug']}")
        elif img_at >= 0 or "nophoto" in text:
            raise SystemExit(f"photoless page still shows a photo box: {product['slug']}")
        fresh = show_price(product)
        head = text.split("Also popular")[0]
        if fresh:
            if money(product["price"]) not in head:
                raise SystemExit(f"missing price for {product['slug']}")
        else:
            if re.search(r"\$\d", head):
                raise SystemExit(f"stale or missing price still rendered: {product['slug']}")
            if "Check today's price" not in head:
                raise SystemExit(f"missing check-today button: {product['slug']}")
        if "FAQPage" not in text:
            raise SystemExit(f"missing FAQ schema: {product['slug']}")
        if product["url"] not in text:
            raise SystemExit(f"missing product url: {product['slug']}")
    stale = {"price": 10, "price_checked": "2020-01-01"}
    if show_price(stale):
        raise SystemExit("a price older than 72 hours would still render")
    fresh = {"price": 169.99, "price_checked": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if not dollars_allowed("Free standard shipping applies on orders over $100.", fresh):
        raise SystemExit("a shipping threshold was hidden")
    if dollars_allowed("Hunter lists the boot at $225.00.", fresh):
        raise SystemExit("a replaced price would still render")
    if dollars_allowed("Listed at $225.00 with free shipping over $100.", fresh):
        raise SystemExit("a replaced price rode along with a shipping threshold")
    seasonal = re.compile(r"black friday|cyber monday", re.I)

    def fields(text):
        found = {}
        title = re.search(r"<title>([^<]*)</title>", text)
        desc = re.search(r'<meta name="description" content="([^"]*)"', text)
        og = re.search(r'<meta property="og:title" content="([^"]*)"', text)
        h1 = re.search(r"<h1>([^<]*)</h1>", text)
        found["title"] = html.unescape(title.group(1)) if title else ""
        found["description"] = html.unescape(desc.group(1)) if desc else ""
        found["og:title"] = html.unescape(og.group(1)) if og else ""
        found["h1"] = html.unescape(h1.group(1)) if h1 else ""
        return found

    for path in html_files:
        rel = str(path.relative_to(OUT))
        info = fields(path.read_text())
        archive = rel.startswith("black-friday-")
        if archive:
            if "(archive)" not in info["title"] or "(archive)" not in info["h1"]:
                raise SystemExit(f"archive page is missing the archive label: {rel}")
            continue
        for name, value in info.items():
            if seasonal.search(value):
                raise SystemExit(f"{name} still mentions a past sale event: {rel}: {value}")
    bf = (OUT / "black-friday-outerwear-boot-deals" / "index.html").read_text()
    jackets_archive = (OUT / "black-friday-jacket-deals" / "index.html").read_text()
    if f'rel="canonical" href="{absolute("")}"' not in bf:
        raise SystemExit("outerwear archive canonical is not the home hub")
    if f'rel="canonical" href="{absolute("jackets")}"' not in jackets_archive:
        raise SystemExit("jacket archive canonical is not the jackets hub")
    home = (OUT / "index.html").read_text()
    if HOME_TITLE not in home.split("</h1>", 1)[0]:
        raise SystemExit("home h1 is not the December title")
    if "id='holiday-gifts'" not in home:
        raise SystemExit("home page missing holiday gift hubs")
    for gift in ("gifts/christmas-gifts-for-him", "gifts/christmas-gifts-for-her", "gifts/winter-boots", "gifts/rain-boots"):
        if href(gift) not in home:
            raise SystemExit(f"home page missing gift hub {gift}")
    if "Prices checked" not in home:
        raise SystemExit("home page missing the prices-checked line")
    nav = home.split("<nav>", 1)[1].split("</nav>", 1)[0]
    if seasonal.search(nav):
        raise SystemExit("nav still names a past sale event")
    boots_page = (OUT / "best" / "mens-winter-boots" / "index.html").read_text()
    lead_name = re.search(r'class="lead-name"><b>([^<]+)', boots_page)
    if not lead_name or "2976" in lead_name.group(1):
        raise SystemExit("out of stock boot leads the men's winter boots page")
    shown = sum(1 for p in PRODUCTS.values() if show_price(p))
    print(f"pages={len(html_files)} deals={len(deal_pages)} priced={shown}")


def main():
    example = links.self_check()
    print(f"awin example {example}")
    images.localize(DATA)
    if OUT.exists():
        for child in sorted(OUT.rglob("*"), reverse=True):
            if child.is_file():
                child.unlink()
            elif child.is_dir():
                child.rmdir()
    OUT.mkdir(parents=True, exist_ok=True)
    build_guides()
    vs_page()
    for product in PRODUCTS.values():
        render_deal(product)
    render_indexes()
    render_static()
    render_black_friday()
    render_home()
    write_feeds()
    assert_site()


if __name__ == "__main__":
    main()
