# Madagascar Briefing website

The public website of Madagascar Briefing (www.madagascarbriefing.com), hosted for free on GitHub Pages.
The weekly email is still sent from beehiiv; this site holds the archive and the In Depth pieces.

## How it works

- `content/editions.json` lists every weekly edition (newest first): slug, title, subtitle, date, topics.
- `content/editions/<slug>.html` is the body of each edition. Its address is `/p/<slug>`, the same as on beehiiv.
- `content/in-depth.json` and `content/in-depth/<slug>.html` hold the In Depth pieces (`/in-depth/<slug>`).
- `content/site.json` holds the tagline, links, authors and the beehiiv subscribe form address.
- `static/` holds covers (`static/covers/<slug>.jpg`), photos (`static/images/<slug>/`), logo files and the stylesheet.
- `build.py` turns all of this into the finished site in `public/`. GitHub runs it on every push and publishes the result.

## Adding a new edition

1. Add the cover as `static/covers/<slug>.jpg` and photos under `static/images/<slug>/`.
2. Add `content/editions/<slug>.html` (same structure as the others: `h2.band` section headers, `div.item`, `div.take`).
3. Add an entry at the top of `content/editions.json`.
4. Push. The site updates in about a minute.

Topics used for the filters: `macro`, `politics`, `energy`, `currency-trade`, `commodities`.
