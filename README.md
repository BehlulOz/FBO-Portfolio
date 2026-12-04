# Behlul Ozkul – portfolio

Static site, served by GitHub Pages from `main`. `index.html` holds the page and its data; `media/` holds the ads, designs and `media/lib/` the video thumbnails.

## Daily numbers

`.github/workflows/daily-update.yml` runs `scripts/update.py` every morning. It reads YouTube view counts, subscriber counts and new uploads, adds thumbnails for new videos, and rebuilds `index.html` from `scripts/template.html`. Run it by hand from the Actions tab ("Run workflow").

Instagram numbers need a signed-in session, so they live in `data/site.json` (`ig` list, `ig_followers`, `ig_counted`) and are updated by hand.

Edit page text and layout in `scripts/template.html`, not in `index.html`, or the next update overwrites it.
