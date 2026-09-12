#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_end_status_gui.py — Check truyen "Dang tiep dien" trong origin/ xem tren
alicesw.com da doi thanh "Da hoan thanh" chua. Co cua so tien do.

Dung lai logic tu _check_end_status.py (doc header, parse trang thai, cache).
"""

import threading
import queue
from pathlib import Path
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox

import _check_end_status as core

CHECK_URL = "https://www.alicesw.com/novel/46766.html"   # ping thu ket noi


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Check trang thai hoan thanh — alicesw")
        self.geometry("980x620")

        self._stop = False
        self._running = False
        self._cache = core.load_cache()
        self._files = sorted(core.ORIGIN_DIR.glob("*_origin.txt"))
        self._newly_end = []
        self._q = queue.Queue()

        core._log = self._log_from_thread     # dieu huong log cua module ra UI

        self._build_ui()
        self._refresh_stats()
        self._drain_queue()

    # ── UI ───────────────────────────────────────────────
    def _build_ui(self):
        # Hang tuy chon
        opt = tk.Frame(self)
        opt.pack(fill="x", padx=10, pady=(8, 2))

        tk.Label(opt, text="Luong:").pack(side="left")
        self._sp_workers = tk.Spinbox(opt, from_=1, to=8, width=4)
        self._sp_workers.delete(0, "end"); self._sp_workers.insert(0, "2")
        self._sp_workers.pack(side="left", padx=(2, 12))

        tk.Label(opt, text="Delay (s):").pack(side="left")
        self._sp_delay = tk.Spinbox(opt, from_=0.5, to=10, increment=0.5, width=5, format="%.1f")
        self._sp_delay.delete(0, "end"); self._sp_delay.insert(0, "1.5")
        self._sp_delay.pack(side="left", padx=(2, 12))

        self._var_retry = tk.BooleanVar(value=True)
        tk.Checkbutton(opt, text="Fetch lai truyen bi loi", variable=self._var_retry).pack(side="left")

        self._var_vpn = tk.StringVar(value="none")
        tk.Label(opt, text="  VPN:").pack(side="left")
        ttk.Combobox(opt, textvariable=self._var_vpn, values=["none", "warp", "protonvpn"],
                     width=10, state="readonly").pack(side="left", padx=2)

        self._btn_ping = tk.Button(opt, text="Test ket noi", command=self._on_ping)
        self._btn_ping.pack(side="right")

        # Hang thong ke
        st = tk.Frame(self)
        st.pack(fill="x", padx=10, pady=4)
        self._lbl_total = tk.Label(st, text="Tong: –",        anchor="w", width=16)
        self._lbl_end   = tk.Label(st, text="✓ Hoan thanh: 0", anchor="w", width=20, fg="#1a7a1a")
        self._lbl_open  = tk.Label(st, text="… Tiep dien: 0",  anchor="w", width=18, fg="#2255aa")
        self._lbl_fail  = tk.Label(st, text="✗ Loi: 0",        anchor="w", width=14, fg="#c0392b")
        self._lbl_left  = tk.Label(st, text="Con lai: –",      anchor="w", width=16, fg="#888")
        for w in (self._lbl_total, self._lbl_end, self._lbl_open, self._lbl_fail, self._lbl_left):
            w.pack(side="left")

        self._progress = ttk.Progressbar(self, mode="determinate")
        self._progress.pack(fill="x", padx=10, pady=2)

        self._lbl_cur = tk.Label(self, text="San sang.", anchor="w",
                                 wraplength=950, justify="left")
        self._lbl_cur.pack(fill="x", padx=10)

        self._log = scrolledtext.ScrolledText(self, state="disabled",
                                              font=("Consolas", 9), height=24)
        self._log.pack(fill="both", expand=True, padx=10, pady=4)
        self._log.tag_config("end",  foreground="#1a7a1a")
        self._log.tag_config("open", foreground="#888888")
        self._log.tag_config("fail", foreground="#c0392b")
        self._log.tag_config("info", foreground="#2255aa")

        # Hang nut
        btn = tk.Frame(self)
        btn.pack(fill="x", padx=10, pady=(0, 8))
        self._btn_start = tk.Button(btn, text="Bat dau check", command=self._on_start,
                                    bg="#27ae60", fg="white", font=("Arial", 10, "bold"), width=16)
        self._btn_start.pack(side="left")
        self._btn_stop = tk.Button(btn, text="Dung", command=self._on_stop,
                                   bg="#e74c3c", fg="white", font=("Arial", 10, "bold"),
                                   width=10, state="disabled")
        self._btn_stop.pack(side="left", padx=6)
        tk.Button(btn, text="Xuat bao cao", command=self._on_report, width=14).pack(side="left", padx=6)
        self._btn_rename = tk.Button(btn, text="Doi ten sang _end", command=self._on_rename,
                                     bg="#2c3e50", fg="white", width=18)
        self._btn_rename.pack(side="left", padx=6)

    # ── Log / thong ke ───────────────────────────────────
    def _log_from_thread(self, text, tag="info"):
        """core._log goi tu worker thread -> day vao queue."""
        self._q.put((text, tag))

    def _drain_queue(self):
        try:
            while True:
                text, tag = self._q.get_nowait()
                self._write(text, tag)
        except queue.Empty:
            pass
        self.after(120, self._drain_queue)

    def _write(self, text, tag="info"):
        self._log.configure(state="normal")
        self._log.insert("end", text + "\n", tag)
        self._log.see("end")
        self._log.configure(state="disabled")

    def _counts(self):
        end = open_ = fail = 0
        for v in self._cache.values():
            if v.get("error"):
                fail += 1
            elif core._is_completed(v.get("status", "")):
                end += 1
            else:
                open_ += 1
        return end, open_, fail

    def _refresh_stats(self):
        end, open_, fail = self._counts()
        checked = end + open_
        self._lbl_total.configure(text=f"Tong: {len(self._files)}")
        self._lbl_end.configure(text=f"✓ Hoan thanh: {end}")
        self._lbl_open.configure(text=f"… Tiep dien: {open_}")
        self._lbl_fail.configure(text=f"✗ Loi: {fail}")
        self._lbl_left.configure(text=f"Con lai: {len(self._files) - checked - fail}")

    # ── Hanh dong ────────────────────────────────────────
    def _on_ping(self):
        self._btn_ping.configure(state="disabled", text="Dang test...")

        def run():
            soup = core.fetch_page(CHECK_URL, retries=1, delay=0)
            if soup is None:
                self._q.put(("[!] Khong ra duoc alicesw.com — kiem tra VPN truoc khi chay.", "fail"))
            else:
                self._q.put((f"[OK] Ket noi tot. Trang thai truyen mau: "
                             f"{core.parse_status(soup) or '(khong doc duoc)'}", "end"))
            self.after(0, lambda: self._btn_ping.configure(state="normal", text="Test ket noi"))

        threading.Thread(target=run, daemon=True).start()

    def _todo(self):
        out = []
        for p in self._files:
            e = self._cache.get(p.name)
            if e is None:
                out.append(p)
            elif e.get("error") and e["error"] != "nourl" and self._var_retry.get():
                out.append(p)
        return out

    def _on_start(self):
        if self._running:
            return
        todo = self._todo()
        if not todo:
            messagebox.showinfo("Xong roi", "Tat ca truyen da check. Bam 'Xuat bao cao'.")
            return
        core.VPN_TYPE = self._var_vpn.get()
        self._stop = False
        self._running = True
        self._btn_start.configure(state="disabled")
        self._btn_stop.configure(state="normal", text="Dung")
        self._progress.configure(maximum=len(todo), value=0)
        self._write(f"[i] Can fetch {len(todo)}/{len(self._files)} truyen "
                    f"| {self._sp_workers.get()} luong, delay {self._sp_delay.get()}s "
                    f"| VPN={core.VPN_TYPE}", "info")
        threading.Thread(target=self._worker, args=(todo,), daemon=True).start()

    def _on_stop(self):
        self._stop = True
        self._btn_stop.configure(text="Dang dung...", state="disabled")

    def _worker(self, todo):
        from concurrent.futures import ThreadPoolExecutor, as_completed
        workers = int(self._sp_workers.get())
        delay = float(self._sp_delay.get())

        def work(path):
            if self._stop:
                return None
            url, local_ch = core.read_header(path)
            if not url:
                return path, {"error": "nourl", "local_chapters": local_ch}
            soup = core.fetch_page(url, delay=delay)
            if soup is None:
                return path, {"error": "fetch", "url": url, "local_chapters": local_ch}
            status = core.parse_status(soup)
            rec = {"url": url, "status": status, "local_chapters": local_ch, "web_chapters": 0}
            if core._is_completed(status):
                rec["web_chapters"] = core.count_web_chapters(url, delay)
            return path, rec

        n = 0
        try:
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futs = [ex.submit(work, p) for p in todo]
                for fut in as_completed(futs):
                    res = fut.result()
                    if res is None:
                        continue
                    path, rec = res
                    self._cache[path.name] = rec
                    n += 1

                    local_ch = rec.get("local_chapters", 0)
                    if rec.get("error") == "nourl":
                        line, tag = f"✗  {path.name}  (header khong co URL)", "fail"
                    elif rec.get("error"):
                        line, tag = f"✗  {path.name}  (fetch loi)", "fail"
                    elif core._is_completed(rec["status"]):
                        web_ch = rec.get("web_chapters", 0)
                        more = f"  ** CHUONG MOI {local_ch}→{web_ch}, CAN TAI LAI" \
                               if web_ch > local_ch else ""
                        line = f"✓  {path.name}  [{rec['status']}]  {rec['url']}{more}"
                        tag = "end"
                    else:
                        line, tag = f"…  {path.name}  [{rec['status']}]", "open"

                    self._q.put((f"[{n}/{len(todo)}] {line}", tag))
                    self.after(0, lambda v=n: self._progress.configure(value=v))
                    self.after(0, lambda nm=path.name: self._lbl_cur.configure(text=nm))
                    self.after(0, self._refresh_stats)

                    if n % 20 == 0:
                        core.save_cache(self._cache)
        finally:
            core.save_cache(self._cache)
            self._q.put(("— Da luu cache. Dong cua so van giu duoc tien do. —", "info"))
            self.after(0, self._on_worker_done)

    def _on_worker_done(self):
        self._running = False
        self._btn_start.configure(state="normal")
        self._btn_stop.configure(state="disabled", text="Dung")
        self._lbl_cur.configure(text="✓ Xong luot nay.")
        self._refresh_stats()

    def _on_report(self):
        self._newly_end = core.build_report(self._files, self._cache)
        end, open_, fail = self._counts()
        self._write(f"[i] Da xuat bao cao: {core.REPORT}", "info")
        self._write(f"[i] Hoan thanh={end}  tiep dien={open_}  loi={fail}", "info")

    def _on_rename(self):
        newly = core.build_report(self._files, self._cache)
        can = [r for r in newly if r[3] <= r[4]]
        skip = len(newly) - len(can)
        if not can:
            messagebox.showinfo("Khong co gi doi ten",
                                f"Khong co truyen nao doi ten duoc.\n"
                                f"({skip} truyen da hoan thanh nhung co chuong moi → phai tai lai)")
            return
        if not messagebox.askyesno(
                "Xac nhan doi ten",
                f"Doi ten {len(can)} file sang _end (ca ban origin va translated)?\n\n"
                f"Bo qua {skip} truyen co chuong moi — nhung cai do phai tai lai."):
            return

        renamed = 0
        for path, url, status, web_ch, local_ch in can:
            if not path.exists():
                continue
            try:
                path.rename(path.with_name(path.name.replace("_origin.txt", "_origin_end.txt")))
                renamed += 1
            except Exception as e:
                self._write(f"✗ rename {path.name}: {e}", "fail")
                continue
            t_old = core.TRANS_DIR / path.name.replace("_origin.txt", ".txt")
            if t_old.exists():
                try:
                    t_old.rename(t_old.with_name(t_old.name[:-4] + "_end.txt"))
                except Exception as e:
                    self._write(f"✗ rename translated {t_old.name}: {e}", "fail")

        self._write(f"[OK] Doi ten {renamed} file. Bo qua {skip} file co chuong moi.", "end")
        self._files = sorted(core.ORIGIN_DIR.glob("*_origin.txt"))
        self._refresh_stats()


if __name__ == "__main__":
    App().mainloop()
