"""Builds the static live TV add-on from kanallar.m3u. GitHub runs it by itself when the list is
edited there (.github/workflows/iptv.yml); by hand: run, commit and push.

  python iptv/build_addon.py            write manifest.json, catalog/, meta/ and stream/
  python iptv/build_addon.py --cards    also draw the missing channel cards (kart/, needs Pillow and the network);
                                         delete a card to have it drawn again
  python iptv/build_addon.py --check    also ask every channel for its playlist (needs the network)

Address to install in the app: https://raw.githubusercontent.com/FeridunDuran/NuvioTV/turbo/iptv/manifest.json
"""
import io
import json
import re
import shutil
import sys
import unicodedata
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

HERE = Path(__file__).resolve().parent
TYPE = "channel"  # The app treats this type as live; "tv" is its word for series.
CATALOG = "trtv"
BASE = "https://raw.githubusercontent.com/FeridunDuran/NuvioTV/turbo/iptv"
CARD = (400, 225)
LETTERS = str.maketrans("ıİşŞğĞçÇöÖüÜ", "iIsSgGcCoOuU")


def slug(name):
    text = unicodedata.normalize("NFKD", name.translate(LETTERS)).encode("ascii", "ignore").decode().lower()
    return "trtv-" + re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def parse(text):
    channels, info = [], None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF"):
            attributes, _, name = line.partition(",")
            fields = dict(re.findall(r'([\w-]+)="([^"]*)"', attributes))
            info = {"name": name.strip(), "logo": fields.get("tvg-logo", ""), "group": fields.get("group-title", "")}
        elif line and not line.startswith("#"):
            if not info or not info["name"]:
                raise SystemExit(f"Address without a name line: {line[:60]}")
            channels.append({**info, "id": slug(info["name"]), "url": line})
            info = None
    ids = [channel["id"] for channel in channels]
    repeated = sorted({i for i in ids if ids.count(i) > 1})
    if repeated:
        raise SystemExit(f"Two channels with the same name: {', '.join(repeated)}")
    return channels


def fetch_logo(address):
    if not address:
        return None
    request = urllib.request.Request(address, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return Image.open(io.BytesIO(response.read())).convert("RGBA")
    except Exception:
        return None


def draw_card(channel):
    """Logos come in every shape and some are gone: each channel gets one 16:9 card, logo or name."""
    card = Image.new("RGB", CARD, (27, 29, 35))
    logo = fetch_logo(channel["logo"])
    if logo and (box := logo.getbbox()):
        logo = ImageOps.contain(logo.crop(box), (280, 140), Image.LANCZOS)
        place = ((CARD[0] - logo.width) // 2, (CARD[1] - logo.height) // 2)
        small = logo.resize((40, 40))
        pixels = [small.getpixel((x, y)) for x in range(40) for y in range(40)]
        solid = [p for p in pixels if p[3] > 128]
        if sum(sum(p[:3]) < 190 for p in solid) > 0.2 * len(solid):
            card.paste((226, 228, 233), (0, 0, *CARD))  # Dark lettering needs a light card.
        card.paste(logo, place, logo)
    else:
        draw = ImageDraw.Draw(card)
        size = 54
        while size > 22 and draw.textlength(channel["name"], font=font(size)) > 360:
            size -= 2
        draw.text((CARD[0] // 2, CARD[1] // 2), channel["name"], font=font(size), fill=(240, 241, 244), anchor="mm")
    card.save(card_file(channel), quality=82)
    return bool(logo)


def font(size):
    for name in ("arialbd.ttf", "DejaVuSans-Bold.ttf"):  # Windows, Linux
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


def card_file(channel):
    return HERE / "kart" / f"{channel['id']}.webp"


def files(channels):
    previews = []
    for channel in channels:
        meta = {"id": channel["id"], "type": TYPE, "name": channel["name"], "posterShape": "landscape",
                "genres": [channel["group"]] if channel["group"] else []}
        poster = f"{BASE}/kart/{channel['id']}.webp"
        meta.update(poster=poster, background=poster)
        previews.append(meta)
        yield f"meta/{TYPE}/{channel['id']}.json", {
            "meta": {**meta, "behaviorHints": {"defaultVideoId": channel["id"]}}}
        yield f"stream/{TYPE}/{channel['id']}.json", {
            "streams": [{"name": "Canlı", "title": channel["name"], "url": channel["url"]}]}
    yield f"catalog/{TYPE}/{CATALOG}.json", {"metas": previews}
    yield "manifest.json", {
        "id": "tr.feridunduran.canlitv", "version": "1.0.0", "name": "Canlı TV",
        "description": "Ücretsiz yayın yapan Türk televizyon kanalları.",
        "types": [TYPE], "idPrefixes": ["trtv-"], "resources": ["catalog", "meta", "stream"],
        "catalogs": [{"type": TYPE, "id": CATALOG, "name": "Canlı TV"}]}


def answer(channel):
    request = urllib.request.Request(channel["url"], headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            return "ok" if response.read(64).lstrip().startswith(b"#EXTM3U") else "not a playlist"
    except Exception as error:
        return type(error).__name__ + " " + str(getattr(error, "code", ""))


def main():
    channels = parse((HERE / "kanallar.m3u").read_text(encoding="utf-8"))
    for folder in ("catalog", "meta", "stream"):
        shutil.rmtree(HERE / folder, ignore_errors=True)
    for path, content in files(channels):
        target = HERE / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(content, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(channels)} channels written")
    if "--cards" in sys.argv:
        (HERE / "kart").mkdir(exist_ok=True)
        with ThreadPoolExecutor(8) as pool:
            drawn = list(pool.map(draw_card, [c for c in channels if not card_file(c).is_file()]))
        print(f"{sum(drawn)} new cards with a logo, {drawn.count(False)} with the name")
        for old in set((HERE / "kart").glob("*.webp")) - {card_file(c) for c in channels}:
            old.unlink()
    missing = [c["name"] for c in channels if not card_file(c).is_file()]
    if missing:
        print("No card yet, run with --cards:", ", ".join(missing))
    if "--check" in sys.argv:
        with ThreadPoolExecutor(12) as pool:
            results = list(pool.map(answer, channels))
        for channel, result in zip(channels, results):
            if result != "ok":
                print(f"  {channel['name']}: {result}")
        print(f"{results.count('ok')} of {len(channels)} answered")


if __name__ == "__main__":
    main()
