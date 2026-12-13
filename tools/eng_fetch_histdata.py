"""Download HistData.com 1-minute ZIPs for any pair (default XAUUSD).

HistData gates each year behind a token: the year page carries `tk` in a hidden form and
the file comes from a POST to /get.php with that token plus platform/timeframe/fxpair.

Usage:
    python tools/eng_fetch_histdata.py --pair XAUUSD --start 2009 --end 2020
    python tools/eng_fetch_histdata.py --pair XAGUSD --start 2009 --end 2026 --out D:/histdata
"""
from __future__ import annotations

import argparse
import http.cookiejar
import re
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

BASE = "https://www.histdata.com"
YEAR_URL = BASE + "/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/{pair}/{y}"
GET_URL = BASE + "/get.php"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"


def _opener():
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def _get(op, url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Referer": BASE + "/download-free-forex-data/"})
    return op.open(req, timeout=60).read()


def download_year(op, pair: str, year: int, out_dir: Path) -> Path | None:
    page_url = YEAR_URL.format(pair=pair.lower(), y=year)
    page = _get(op, page_url).decode("utf-8", "ignore")
    m = re.search(r'name="tk"[^>]*value="([0-9a-f]+)"', page)
    if not m:
        print(f"  {year}: no tk token (unavailable?)")
        return None
    payload = urllib.parse.urlencode({
        "tk": m.group(1), "date": str(year), "datemonth": str(year),
        "platform": "ASCII", "timeframe": "M1", "fxpair": pair.upper(),
    }).encode()
    req = urllib.request.Request(GET_URL, data=payload, headers={
        "User-Agent": UA, "Referer": page_url,
        "Content-Type": "application/x-www-form-urlencoded"})
    body = op.open(req, timeout=240).read()
    if len(body) < 1000:
        print(f"  {year}: response too small ({len(body)} B)")
        return None
    zp = out_dir / f"{pair.upper()}_{year}.zip"
    zp.write_bytes(body)
    print(f"  {year}: {len(body):,} B -> {zp.name}")
    return zp


def unpack(zp: Path, pair: str, out_dir: Path) -> Path | None:
    try:
        with zipfile.ZipFile(zp) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".csv")]
            if not names:
                print(f"  {zp.name}: no CSV inside")
                return None
            data = z.read(names[0])
    except zipfile.BadZipFile:
        print(f"  {zp.name}: not a zip")
        return None
    csv_path = out_dir / f"{pair.upper()}_{zp.stem.split(chr(95))[-1]}.csv"
    csv_path.write_bytes(data)
    print(f"  {zp.stem}: unpacked -> {csv_path.name} ({len(data):,} B)")
    return csv_path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", default="XAUUSD")
    ap.add_argument("--start", type=int, default=2009)
    ap.add_argument("--end", type=int, default=2020)
    ap.add_argument("--out", default=r"D:/project/2026/PA_Agent/_histdata")
    args = ap.parse_args()
    pair = args.pair.upper()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    op = _opener()
    made = []
    for y in range(args.start, args.end + 1):
        csvp = out_dir / f"{pair}_{y}.csv"
        if csvp.exists():
            print(f"  {y}: already unpacked")
            made.append(csvp)
            continue
        try:
            zp = out_dir / f"{pair}_{y}.zip"
            if not zp.exists():
                zp = download_year(op, pair, y, out_dir)
            if zp is not None:
                p = unpack(zp, pair, out_dir)
                if p:
                    made.append(p)
        except Exception as e:
            print(f"  {y}: FAILED {str(e)[:120]}")
        time.sleep(1.2)
    print(f"done {pair}: {len(made)} yearly CSVs in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
