# Affiliate programs

AUTER and The Jacket Maker are approved on Awin for publisher `3128392`. Their buttons are tracking links. Do not request a click URL, including `awin1.com`. Price checks use the plain product page in `data/links.json`.

- AUTER — Awin advertiser `126173`, 16% commission, 30-day cookie. Brand site `https://auter.co/`. `network` is `awin` and `tracked` is true.
- The Jacket Maker — Awin advertiser `90071`. Brand site `https://www.thejacketmaker.com/`. `network` is `awin` and `tracked` is true. Commission rate is whatever Awin shows; it is not entered here.

Set `tracked` to false on one of those merchants to turn that brand's buttons back into plain product URLs.

CJ applications are still pending. Commission figures below are the rates to use once the program shows them. Frye's rate was not provided, so it is left blank.

- Columbia — CJ advertiser 2844548, 8%.
- Sorel — CJ advertiser 2854924, 8%.
- Canada Goose — CJ advertiser 5511596, 5%.
- Hunter Boots — CJ advertiser 6578297, 4%.
- Dr. Martens US — CJ advertiser 5241344, 4%.
- Thursday Boot Company — CJ advertiser 6533705, 4.5%.
- Frye — CJ advertiser 5111696. Commission rate is whatever CJ shows after approval.

Xtratuf and Muck Boot Company are linked with plain product URLs. No program is on file.

Patagonia (Down Sweater, Better Sweater), The North Face (1996 Retro Nuptse), and UGG are comparison names only. No buy link.

When a CJ program is approved, set `merchants.<id>.deep_link` in `data/links.json` to that program's CJ click base (`/click-<publisher>-<ad>`). Leave every product `url` as the plain merchant page. The build adds `sid`. Awin approvals use `network`, `awin_advertiser_id`, and `tracked` instead of `deep_link`.
