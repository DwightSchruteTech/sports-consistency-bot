"""Download and normalize NBA & NFL team PNG logos from ESPN's public CDN.

Logos are resized to 128x128 RGBA PNGs and saved under assets/logos/{league}/{abbr}.png
so runtime rendering requires zero network access or SVG rasterization.
"""

from __future__ import annotations

import io
import json
import time
import urllib.request
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
LOGOS_DIR = ROOT / "assets" / "logos"

LEAGUE_URLS = {
    "nba": "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams",
    "nfl": "https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams",
}


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_png_128(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read()
    img = Image.open(io.BytesIO(raw)).convert("RGBA")
    img.thumbnail((128, 128), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    offset = ((128 - img.width) // 2, (128 - img.height) // 2)
    canvas.paste(img, offset, img)
    out = io.BytesIO()
    canvas.save(out, format="PNG", optimize=True)
    return out.getvalue()


def main() -> None:
    for league, url in LEAGUE_URLS.items():
        out_dir = LOGOS_DIR / league
        out_dir.mkdir(parents=True, exist_ok=True)
        data = fetch_json(url)
        teams = data["sports"][0]["leagues"][0]["teams"]
        count = 0
        for item in teams:
            team = item["team"]
            abbr = team["abbreviation"].lower()
            logos = team.get("logos") or []
            logo_url = logos[0]["href"] if logos else None
            if not logo_url:
                continue
            png_bytes = fetch_png_128(logo_url)
            (out_dir / f"{abbr}.png").write_bytes(png_bytes)
            count += 1
            time.sleep(0.05)
        print(f"Saved {count} {league.upper()} logos to {out_dir}")


if __name__ == "__main__":
    main()
