#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Check lai tren web: truyen nao trong origin/ dang la "Dang tiep dien" (_origin.txt)
nhung tren alicesw.com da doi thanh "Da hoan thanh".

Doc URL nguon tu header tung file -> fetch trang novel -> so sanh trang thai.
Co cache resume: chay lai chi fetch nhung truyen chua check duoc.

Su dung:
    py -u _check_end_status.py                     # check tat ca (cham, an toan)
    py -u _check_end_status.py --limit 20          # test nhanh
    py -u _check_end_status.py --vpn protonvpn     # tu doi IP khi bi chan
    py -u _check_end_status.py --retry-failed      # chi fetch lai nhung cai loi
    py -u _check_end_status.py --report-only       # chi xuat bao cao tu cache
    py -u _check_end_status.py --rename            # doi ten file sang _end
"""

import re
import sys
import time
import json
import argparse
import threading
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from bs4 import BeautifulSoup

BASE_DIR   = Path(__file__).parent
ORIGIN_DIR = BASE_DIR / "downloaded" / "origin"
TRANS_DIR  = BASE_DIR / "downloaded" / "translated"
REPORT     = BASE_DIR / "downloaded" / "da_hoan_thanh_moi.txt"
CACHE      = BASE_DIR / "downloaded" / "_end_check_cache.json"

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"),
    "Accept-Language": "vi,en-US;q=0.9",
}
session = requests.Session()
session.headers.update(HEADERS)

VPN_TYPE = "none"

_print_lock  = threading.Lock()
_cache_lock  = threading.Lock()
_rotate_lock = threading.Lock()
_last_rotate = 0.0


def _log(msg):
    with _print_lock:
        print(msg, flush=True)


def _is_completed(status: str) -> bool:
    """Giong logic _is_completed trong alicesw_downloader.py."""
    s = status.lower()
    return ("hoàn thành" in s or "kết thúc" in s or "đã kết" in s
            or "已完结" in status or "完结" in status)


def rotate_ip() -> bool:
    """Doi IP. Throttle 60s de nhieu thread khong rotate lien tuc."""
    global _last_rotate
    if VPN_TYPE == "none":
        return False
    with _rotate_lock:
        if time.time() - _last_rotate < 60:
            return False   # vua doi IP -> khong xoay nua
        _log(f"  [VPN] Bi chan -> doi IP qua {VPN_TYPE}...")
        try:
            import subprocess
            if VPN_TYPE == "protonvpn":
                subprocess.run([sys.executable, str(BASE_DIR / "protonvpn_change_ip.py")],
                               timeout=180, capture_output=True)
            elif VPN_TYPE == "warp":
                subprocess.run(["warp-cli", "disconnect"], timeout=60, capture_output=True)
                time.sleep(2)
                subprocess.run(["warp-cli", "connect"], timeout=60, capture_output=True)
                time.sleep(5)
            _last_rotate = time.time()
            session.close()
            session.headers.update(HEADERS)
            return True
        except Exception as e:
            _log(f"  [VPN] Doi IP that bai: {e}")
            return False


# ── Cache ────────────────────────────────────────────────

def load_cache() -> dict:
    if CACHE.exists():
        try:
            return json.loads(CACHE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_cache(cache: dict):
    with _cache_lock:
        CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")


# ── Doc / fetch ──────────────────────────────────────────

def read_header(path: Path):
    """Lay URL nguon + so chuong tu header file origin."""
    url = ""
    chapters = 0
    try:
        with open(path, encoding="utf-8") as f:
            for _ in range(15):
                line = f.readline()
                if not line:
                    break
                if "Nguồn" in line:
                    m = re.search(r"(https?://\S+)", line)
                    if m:
                        url = m.group(1).strip()
                elif "Chương" in line and ":" in line:
                    m = re.search(r":\s*(\d+)", line)
                    if m:
                        chapters = int(m.group(1))
    except Exception as e:
        _log(f"  [ERR doc header] {path.name}: {e}")
    return url, chapters


def parse_status(soup) -> str:
    for p in soup.select("div.novel_info p"):
        text = p.get_text(separator=" ")
        if "Trạng thái" in text:
            return re.sub(r"Trạng\s*thái\s*[：:]\s*", "", text).strip()
        if "状" in text and "态" in text:
            return re.sub(r"[状态：:\s]+", "", text).strip()
    return ""


def fetch_page(url: str, retries: int = 4, delay: float = 1.0):
    """GET -> BeautifulSoup, backoff tang dan, doi IP khi that bai lien tiep."""
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=25)
            resp.raise_for_status()
            resp.encoding = "utf-8"
            time.sleep(delay)
            return BeautifulSoup(resp.text, "html.parser")
        except Exception as e:
            if attempt == retries - 1:
                _log(f"  [ERR] {url}: {type(e).__name__}")
                return None
            # Timeout/chan -> cho lau hon roi thu lai, thu doi IP tu lan 2
            if attempt >= 1:
                rotate_ip()
            time.sleep(delay * (attempt + 1) * 3)
    return None


def count_web_chapters(url: str, delay: float) -> int:
    m = re.search(r"/novel/(\d+)\.html", url)
    if not m:
        return 0
    soup = fetch_page(f"https://www.alicesw.com/other/chapters/id/{m.group(1)}.html",
                      retries=2, delay=delay)
    return len(soup.select("ul.mulu_list li")) if soup else 0


# ── Main ─────────────────────────────────────────────────

def build_report(files, cache):
    """Xuat bao cao tu cache. Tra ve list truyen da hoan thanh."""
    newly_end, still_open, failed, no_url = [], [], [], []

    for path in files:
        entry = cache.get(path.name)
        if entry is None:
            continue
        if entry.get("error") == "nourl":
            no_url.append(path.name)
        elif entry.get("error"):
            failed.append((path.name, entry.get("url", "")))
        else:
            rec = (path, entry.get("url", ""), entry.get("status", ""),
                   entry.get("web_chapters", 0), entry.get("local_chapters", 0))
            (newly_end if _is_completed(rec[2]) else still_open).append(rec)

    more_chaps = [r for r in still_open if r[3] > r[4] > 0]

    L = []
    L.append("=" * 70)
    L.append("BAO CAO: TRUYEN CHUA _end DA HOAN THANH TREN WEB CHUA?")
    L.append("=" * 70)
    L.append(f"Tong truyen chua _end : {len(files)}")
    L.append(f"Da check duoc         : {len(newly_end) + len(still_open)}")
    L.append(f"-> DA HOAN THANH      : {len(newly_end)}")
    L.append(f"-> Con tiep dien      : {len(still_open)}")
    L.append(f"Fetch loi (chua ro)   : {len(failed)}")
    L.append(f"Khong doc duoc URL    : {len(no_url)}")
    L.append("")
    L.append(f"[1] DA HOAN THANH TREN WEB ({len(newly_end)})")
    L.append("-" * 70)
    for path, url, status, web_ch, local_ch in sorted(newly_end, key=lambda r: r[0].name):
        flag = f"   ** CO CHUONG MOI {local_ch} -> {web_ch}, CAN TAI LAI" if web_ch > local_ch else ""
        L.append(path.name)
        L.append(f"    {url}   [{status}]  local={local_ch} web={web_ch}{flag}")
    L.append("")
    L.append(f"[2] CON TIEP DIEN NHUNG CO CHUONG MOI ({len(more_chaps)})")
    L.append("-" * 70)
    for path, url, status, web_ch, local_ch in sorted(more_chaps, key=lambda r: r[3] - r[4],
                                                      reverse=True):
        L.append(path.name)
        L.append(f"    {url}   local={local_ch} web={web_ch} (+{web_ch - local_ch})")
    L.append("")
    if failed:
        L.append(f"[3] FETCH LOI - CHAY LAI VOI --retry-failed ({len(failed)})")
        L.append("-" * 70)
        for name, url in failed:
            L.append(f"{name}  ->  {url}")
        L.append("")
    if no_url:
        L.append(f"[4] KHONG DOC DUOC URL TRONG HEADER ({len(no_url)})")
        L.append("-" * 70)
        L.extend(no_url)

    REPORT.write_text("\n".join(L), encoding="utf-8")

    print(f"\n{'='*60}")
    print(f"  Tong chua _end : {len(files)}")
    print(f"  Da check       : {len(newly_end) + len(still_open)}")
    print(f"  DA HOAN THANH  : {len(newly_end)}")
    print(f"  Con tiep dien  : {len(still_open)}  (co chuong moi: {len(more_chaps)})")
    print(f"  Fetch loi      : {len(failed)}")
    print(f"  Thieu URL      : {len(no_url)}")
    print(f"{'='*60}")
    print(f"[OK] Bao cao: {REPORT}\n")
    return newly_end


def main():
    global VPN_TYPE
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="chi check N truyen dau")
    ap.add_argument("--workers", type=int, default=2, help="so luong (mac dinh 2, dung tang cao)")
    ap.add_argument("--delay", type=float, default=1.5, help="nghi giua cac request (giay)")
    ap.add_argument("--vpn", choices=["protonvpn", "warp", "none"], default="none")
    ap.add_argument("--retry-failed", action="store_true", help="fetch lai nhung cai loi truoc do")
    ap.add_argument("--report-only", action="store_true", help="chi xuat bao cao tu cache")
    ap.add_argument("--rename", action="store_true", help="doi ten file sang _end")
    args = ap.parse_args()
    VPN_TYPE = args.vpn

    files = sorted(ORIGIN_DIR.glob("*_origin.txt"))
    if args.limit:
        files = files[:args.limit]

    cache = load_cache()

    if not args.report_only:
        # Chon truyen can fetch: chua co trong cache, hoac loi (khi --retry-failed)
        todo = []
        for p in files:
            e = cache.get(p.name)
            if e is None:
                todo.append(p)
            elif e.get("error") and e.get("error") != "nourl" and args.retry_failed:
                todo.append(p)

        print(f"[*] {len(files)} truyen chua _end | da cache {len(cache)} | can fetch {len(todo)}")
        if todo:
            print(f"[*] {args.workers} luong, delay {args.delay}s, VPN={VPN_TYPE}\n")

        def work(path):
            url, local_ch = read_header(path)
            if not url:
                return path.name, {"error": "nourl", "local_chapters": local_ch}
            soup = fetch_page(url, delay=args.delay)
            if soup is None:
                return path.name, {"error": "fetch", "url": url, "local_chapters": local_ch}
            status = parse_status(soup)
            rec = {"url": url, "status": status, "local_chapters": local_ch, "web_chapters": 0}
            # Chi dem chuong tren web khi truyen da hoan thanh (giam tai cho site)
            if _is_completed(status):
                rec["web_chapters"] = count_web_chapters(url, args.delay)
            return path.name, rec

        n = 0
        try:
            with ThreadPoolExecutor(max_workers=args.workers) as ex:
                futs = {ex.submit(work, p): p for p in todo}
                for fut in as_completed(futs):
                    name, rec = fut.result()
                    cache[name] = rec
                    n += 1
                    if n % 20 == 0:
                        save_cache(cache)
                        ok = sum(1 for v in cache.values() if not v.get("error"))
                        end = sum(1 for v in cache.values()
                                  if not v.get("error") and _is_completed(v.get("status", "")))
                        _log(f"  ...{n}/{len(todo)}  (cache ok={ok}, da hoan thanh={end})")
        except KeyboardInterrupt:
            print("\n[!] Dung (Ctrl+C). Cache da luu, chay lai de tiep tuc.")
        finally:
            save_cache(cache)

    newly_end = build_report(files, cache)

    if args.rename:
        renamed = skipped = 0
        for path, url, status, web_ch, local_ch in newly_end:
            if not path.exists():
                continue
            if web_ch > local_ch:
                skipped += 1
                continue   # co chuong moi -> phai tai lai, doi ten se sai du lieu
            new_origin = path.with_name(path.name.replace("_origin.txt", "_origin_end.txt"))
            try:
                path.rename(new_origin)
                renamed += 1
            except Exception as e:
                print(f"  [ERR rename] {path.name}: {e}")
                continue
            t_old = TRANS_DIR / path.name.replace("_origin.txt", ".txt")
            if t_old.exists():
                try:
                    t_old.rename(t_old.with_name(t_old.name[:-4] + "_end.txt"))
                except Exception as e:
                    print(f"  [ERR rename translated] {t_old.name}: {e}")
        print(f"[OK] Doi ten {renamed} file. Bo qua {skipped} file co chuong moi (can tai lai).")


if __name__ == "__main__":
    main()
