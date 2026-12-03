# OuterwearDealsDaily

Static deal pages for jackets, parkas, and boots. Owned by Amin Peracha.

- `data/links.json` is the only place outbound product URLs live. Each product is keyed by slug. `price` stays null when the merchant page did not show a number or the page was blocked. `price_checked` is the UTC time that row was last read.
- `scripts/refresh_prices.py` re-reads plain merchant product URLs only. It does not request Awin, CJ, or other tracking links. A price is stored only when that product page shows one.
- The site prints a price only when `price_checked` is within 72 hours. Older rows render as "Check today's price".
- `.github/workflows/refresh-prices.yml` runs that script daily at 11:00 UTC (06:00 ET in standard time), rebuilds, and commits `data/links.json` when it changes. Sitemap `lastmod` uses `content_updated` and each row's check date, not the build clock.
- `merchants.<id>.deep_link` stays null until that CJ program is approved. The build then wraps the product URL and adds `sid` as `{pagetype}-{slug}-{placement}`. While it is null, buttons are the plain product URL with no tracking parameters.
- An approved Awin merchant sets `network` to `awin`, `awin_advertiser_id`, and `tracked` to true. `tracked` is the switch for that brand. The build writes `https://www.awin1.com/cread.php?awinmid=<advertiser id>&awinaffid=3128392&clickref=<sid>&ued=<encoded product url>` and does not request it. `tracked` false keeps the plain product URL.
- Every outbound buy button uses `rel="sponsored nofollow noopener"`.
- `scripts/build.py` writes `site/`. It refuses tracking hosts and does not request them.
- `scripts/links.py` is the SID and click-URL helper. Checks are string checks only.

```bash
python3 scripts/refresh_prices.py
python3 scripts/build.py
```

Environment:

- `SITE_URL` origin, default `https://outerweardealsdaily.com`
- `PATH_PREFIX` default empty

The Pages workflow builds with that origin and an empty prefix. The custom domain is set in the repository Pages settings. Do not add a CNAME file unless a deploy removes the domain.

GitHub Pages deploys from `.github/workflows/pages.yml` on every push to `main`.

Prices were re-read from merchant product pages on 2026-12-03. Columbia, Sorel, and Dr. Martens answered with a block page, so those rows have no price. Sorel Explorer product URLs we tried resolved to the Sorel homepage, so there is no Explorer deal page until a live product URL is added to `data/links.json`.
