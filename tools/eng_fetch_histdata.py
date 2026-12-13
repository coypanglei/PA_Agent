"""Download HistData.com XAUUSD M1 yearly ZIPs (then unpack into the importer format).

HistData gates each year behind a token: the year page carries `tk` in a hidden form, and
the file comes from a POST to /get.php with that token plus platform/timeframe/fxpair.
One token per year page, so the flow is: GET the year page, parse tk, POST get.php.

Usage:
    python tools/eng_fetch_histdata.py --start 2009 --end 2020 --out D:/histdata
"""
from __future__ import annotations

import argparse
import http.cookiejar
import io
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

BASE = "https://www.histdata.com"
YEAR_URL = BASE + "/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/xauusd/{y}"
GET_URL = BASE + "/get.php"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"


def _opener():
    cj = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def _get(op, url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Referer": BASE + "/download-free-forex-data/"})
    return op.open(req, timeout=60).read()


def download_year(op, year: int, out_dir: Path) -> Path | None:
    page = _get(op, YEAR_URL.format(y=year)).decode("utf-8", "ignore")
    m = re.search(r'name="tk"[^>]*value="([0-9a-f]+)"', page)
    if not m:
        print(f"  {year}: no tk token on the page (year unavailable?)")
        return None
    tk = m.group(1)
    payload = urllib.parse.urlencode({
        "tk": tk, "date": str(year), "datemonth": str(year),
        "platform": "ASCII", "timeframe": "M1", "fxpair": "XAUUSD",
    }).encode()
    req = urllib.request.Request(GET_URL, data=payload, headers={
        "User-Agent": UA, "Referer": YEAR_URL.format(y=year),
        "Content-Type": "application/x-www-form-urlencoded",
    })
    body = op.open(req, timeout=180).read()
    if len(body) < 1000:
        print(f"  {year}: response too small ({len(body)} B), skipped")
        return None
    zp = out_dir / f"XAUUSD_{year}.zip"
    zp.write_bytes(body)
    print(f"  {year}: {len(body):,} B -> {zp.name}")
    return zp


def unpack(zp: Path, out_dir: Path) -> Path | None:
    try:
        with zipfile.ZipFile(zp) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".csv")]
            if not names:
                print(f"  {zp.name}: no CSV inside")
                return None
            name = names[0]
            data = z.read(name)
    except zipfile.BadZipFile:
        print(f"  {zp.name}: not a zip (server may have returned HTML)")
        return None
    csv_path = out_dir / (zp.stem + ".csv")
    csv_path.write_bytes(data)
    print(f"  {zp.stem}: unpacked {name} -> {csv_path.name} ({len(data):,} B)")
    return csv_path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=int, default=2009)
    ap.add_argument("--end", type=int, default=2020)
    ap.add_argument("--out", default=r"D:/project/2026/PA_Agent/_histdata")
    args = ap.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    op = _opener()
    made = []
    for y in range(args.start, args.end + 1):
        zp = out_dir / f"XAUUSD_{y}.zip"
        csvp = out_dir / f"XAUUSD_{y}.csv"
        if csvp.exists():
            print(f"  {y}: already unpacked, skipped")
            made.append(csvp)
            continue
        try:
            if not zp.exists():
                zp = download_year(op, y, out_dir)
            if zp is not None:
                p = unpack(zp, out_dir)
                if p:
                    made.append(p)
        except Exception as e:
            print(f"  {y}: FAILED {str(e)[:120]}")
        time.sleep(1.5)
    print(f"done: {len(made)} yearly CSVs in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
