#!/usr/bin/env python3
"""Outbound link rules for OuterwearDealsDaily.

Scripts may read a plain merchant product URL. They must never request a
Commission Junction, Awin, or Rakuten click URL.
"""
import re
import urllib.parse

TRACKING_DOMAINS = (
    "anrdoezrs.net",
    "jdoqocy.com",
    "tkqlhce.com",
    "dpbolvw.net",
    "kqzyfj.com",
    "emjcd.com",
    "awin1.com",
    "click.linksynergy.com",
    "linksynergy.com",
)
BLOCKED_RETAILERS = (
    "amazon.",
    "ebay.",
    "walmart.",
    "nordstromrack.",
    "nordstrom.com",
    "sephora.",
)
REDIRECT_PREFIXES = ("/go/", "/out/", "/redirect/", "/r/")
_CJ_CLICK = re.compile(r"/click-\d+-\d+")
# This publisher's Awin id. Deeplink strings are built locally and never requested.
AWIN_PUBLISHER_ID = "3128392"
_AWIN_CLICK = "https://www.awin1.com/cread.php"


def host_of(url):
    try:
        return (urllib.parse.urlparse(url).hostname or "").lower().rstrip(".")
    except Exception:
        return ""


def host_is(host, domain):
    host = (host or "").lower().rstrip(".")
    return host == domain or host.endswith("." + domain)


def is_tracking_host(host):
    return any(host_is(host, domain) for domain in TRACKING_DOMAINS)


def is_tracking_url(url):
    if not isinstance(url, str) or not url:
        return False
    if is_tracking_host(host_of(url)):
        return True
    low = url.lower()
    return any(domain in low for domain in TRACKING_DOMAINS)


def is_blocked_retailer(url):
    host = host_of(url)
    if not host:
        return False
    return any(host_is(host, domain) or domain in host for domain in BLOCKED_RETAILERS)


def is_redirect_path(path):
    path = path or "/"
    if not path.startswith("/"):
        path = "/" + path
    for prefix in REDIRECT_PREFIXES:
        if path == prefix.rstrip("/") or path.startswith(prefix):
            return True
    return False


def safe_request_url(url):
    """A URL this repo's scripts may GET. Never a tracking URL."""
    if not isinstance(url, str) or not url:
        return None
    if is_tracking_url(url) or is_blocked_retailer(url):
        return None
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return None
    if is_redirect_path(parsed.path):
        return None
    return url


def sid_part(value):
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9-_]+", "-", (value or "").lower())).strip("-")


def make_sid(pagetype, slug, placement, product=""):
    """{pagetype}-{slug}-{placement}, at most 64 characters.

    On a hub page, the product slug is kept in front of the page slug.
    The placement is never the part that is cut.
    """
    typ = sid_part(pagetype) or "site"
    place = sid_part(placement) or "link"
    extra = "" if typ == "deal" else sid_part(product)
    page = sid_part(slug)
    body = "-".join(part for part in (extra, page) if part)
    sid = "-".join(part for part in (typ, body, place) if part)
    if len(sid) <= 64:
        return sid
    budget = 64 - len(typ) - len(place) - 2
    cut = ""
    if body and budget >= 1:
        cut = body[:budget].rstrip("-")
        if len(body) > budget and "-" in cut:
            cut = cut.rsplit("-", 1)[0]
        cut = cut.strip("-")
    sid = "-".join(part for part in (typ, cut, place) if part)
    return sid[:64].strip("-")


def awin_deeplink(product_url, advertiser_id, sid, publisher_id=AWIN_PUBLISHER_ID):
    """Awin deep link string. Callers must not request the result.

    https://www.awin1.com/cread.php?awinmid=<advertiser>&awinaffid=3128392&clickref=<sid>&ued=<encoded product url>
    """
    mid = str(advertiser_id or "").strip()
    aff = str(publisher_id or "").strip()
    if not mid.isdigit():
        raise SystemExit("awin advertiser id must be digits")
    if aff != AWIN_PUBLISHER_ID:
        raise SystemExit("awin publisher id must be 3128392")
    if not sid or not re.fullmatch(r"[a-z0-9_-]+", sid):
        raise SystemExit("awin clickref must be the existing sid")
    query = urllib.parse.urlencode(
        (
            ("awinmid", mid),
            ("awinaffid", aff),
            ("clickref", sid),
            ("ued", product_url),
        )
    )
    return _AWIN_CLICK + "?" + query


def affiliate_url(product_url, deep_link, sid, merchant=None):
    """Plain product URL, or a network deep link when that merchant is switched on.

    CJ uses deep_link, the click base only, such as https://www.anrdoezrs.net/click-1-2.
    Awin uses merchant network "awin" plus tracked true. tracked is the per-merchant switch.
    This function does not request either kind of link.
    """
    if not isinstance(product_url, str) or not product_url:
        return product_url
    if is_tracking_url(product_url) or is_blocked_retailer(product_url):
        raise SystemExit(f"refusing product url: {product_url}")
    row = merchant or {}
    network = (row.get("network") or "").strip().lower()
    if network == "awin":
        if not row.get("tracked"):
            return product_url
        return awin_deeplink(
            product_url,
            row.get("awin_advertiser_id"),
            sid,
            row.get("awin_publisher_id") or AWIN_PUBLISHER_ID,
        )
    if network not in ("", "cj"):
        raise SystemExit(f"unknown affiliate network: {network}")
    link = row.get("deep_link") if merchant is not None else deep_link
    if not link:
        return product_url
    if not is_tracking_url(link):
        raise SystemExit("deep_link must be a CJ click base, or null")
    parsed = urllib.parse.urlparse(link)
    if not _CJ_CLICK.search(parsed.path or ""):
        raise SystemExit("deep_link is missing a /click-<pid>-<ad> path")
    base = link.split("?", 1)[0]
    sid_q = urllib.parse.quote(sid, safe="-_")
    wrapped = base + "?sid=" + sid_q
    product = urllib.parse.urlparse(product_url)
    if (product.path or "") in ("", "/") and not product.query:
        return wrapped
    return wrapped + "&url=" + urllib.parse.quote(product_url, safe="")


def self_check():
    """String checks only. Does not request a tracking URL."""
    sample = "https://auter.co/products/hooded-parka-men"
    sid = "deal-auter-mens-hooded-puffer-parka-cta"
    expect = (
        "https://www.awin1.com/cread.php?awinmid=126173&awinaffid=3128392"
        "&clickref=deal-auter-mens-hooded-puffer-parka-cta"
        "&ued=https%3A%2F%2Fauter.co%2Fproducts%2Fhooded-parka-men"
    )
    merchant_on = {
        "network": "awin",
        "tracked": True,
        "awin_advertiser_id": "126173",
        "deep_link": None,
    }
    merchant_off = dict(merchant_on, tracked=False)
    if awin_deeplink(sample, "126173", sid) != expect:
        raise SystemExit("awin deeplink string mismatch")
    if affiliate_url(sample, None, sid, merchant=merchant_on) != expect:
        raise SystemExit("tracked awin merchant did not build a deeplink")
    if affiliate_url(sample, None, sid, merchant=merchant_off) != sample:
        raise SystemExit("tracked false must keep the plain product url")
    if affiliate_url(sample, None, sid, merchant={"deep_link": None}) != sample:
        raise SystemExit("null CJ deep_link must keep the plain product url")
    if is_tracking_url(expect) is not True:
        raise SystemExit("awin deeplink was not classified as a tracking url")
    if safe_request_url(expect) is not None:
        raise SystemExit("awin deeplink must not be a URL scripts may request")
    return expect
