#!/usr/bin/env python3
"""桌面番茄闹钟 — 系统托盘弹出式，点击托盘图标弹出/收起"""

import tkinter as tk
import json
import os
import threading
from datetime import date
import time as _time  # 用于壁钟计时
from PIL import Image, ImageDraw
import pystray

# ═══════════════════════════════════════════════════════════════
MODES = {
    "work":       ("专注",   25 * 60, "#e85d4a"),
    "shortBreak": ("短休息",  5 * 60, "#4caf84"),
    "longBreak":  ("长休息", 15 * 60, "#4caf84"),
}
CYCLE = ["work", "shortBreak", "work", "shortBreak", "work", "shortBreak", "work", "longBreak"]

DATA_DIR = os.path.expanduser("~/.pomodoro")
DATA_FILE = os.path.join(DATA_DIR, "stats.json")

# ═══════════════════════════════════════════════════════════════
def load_stats():
    try:
        with open(DATA_FILE) as f: return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"sessions": 0, "total_seconds": 0, "date": ""}

def save_stats(s):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(DATA_FILE, "w") as f: json.dump(s, f)

def reset_daily(s):
    today = date.today().isoformat()
    if s["date"] != today:
        s["sessions"], s["total_seconds"], s["date"] = 0, 0, today
        save_stats(s)
    return s

# ═══════════════════════════════════════════════════════════════
def _make_icon(color="#e85d4a", size=32):
    """画一个番茄色圆点图标"""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([4, 4, size - 5, size - 5], fill=color, outline="#fff", width=2)
    # 顶部小叶子
    d.ellipse([size // 2 - 3, 2, size // 2 + 3, 8], fill="#4caf84")
    return img

# ═══════════════════════════════════════════════════════════════
class PomodoroApp:
    def __init__(self):
        self.stats = reset_daily(load_stats())
        self.mode = "work"
        self.remaining = MODES[self.mode][1]
        self.running = False
        self.after_id = None
        self._drag_x = self._drag_y = 0
        self._defaults = {k: v[1] for k, v in MODES.items()}  # 各模式的原始时长

        # ── 创建窗口 ──
        self.root = tk.Tk()
        self.root.title("番茄闹钟")
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"240x280+{sw - 280}+{sh - 420}")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.93)
        self.root.configure(bg="#1e1e1e")

        # 拖动
        self.root.bind("<Button-1>", self._drag_start)
        self.root.bind("<B1-Motion>", self._drag_move)
        self.root.bind("<Button-3>", self._cycle_mode)
        self.root.bind("<MouseWheel>", self._scroll_time)

        # 全局快捷键
        self.root.bind_all("<Key-space>", lambda e: self.toggle())
        self.root.bind_all("<Key-r>",     lambda e: self.reset())
        self.root.bind_all("<Key-s>",     lambda e: self.skip())
        self.root.bind_all("<Key-1>",     lambda e: self.set_mode("work"))
        self.root.bind_all("<Key-2>",     lambda e: self.set_mode("shortBreak"))
        self.root.bind_all("<Key-3>",     lambda e: self.set_mode("longBreak"))

        # 窗口关闭 → 隐藏而非退出
        self.root.protocol("WM_DELETE_WINDOW", self.hide_window)

        self._build_ui()
        self._update_display()

        # 预创建托盘图标（避免每秒重新生成）
        self._icon_red = _make_icon("#e85d4a")
        self._icon_green = _make_icon("#4caf84")

        # ── 系统托盘（回调经 after() 派发到主线程，避免 tkinter 线程安全问题）──
        self.tray = pystray.Icon(
            "pomodoro", self._icon_red, "番茄闹钟",
            menu=pystray.Menu(
                pystray.MenuItem("显示 / 隐藏",
                    lambda: self.root.after(0, self.toggle_window), default=True),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("专注 (25min)",
                    lambda: self.root.after(0, self.set_mode, "work")),
                pystray.MenuItem("短休息 (5min)",
                    lambda: self.root.after(0, self.set_mode, "shortBreak")),
                pystray.MenuItem("长休息 (15min)",
                    lambda: self.root.after(0, self.set_mode, "longBreak")),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("退出", lambda: self.root.after(0, self.quit_app)),
            )
        )

        # 托盘线程
        threading.Thread(target=self.tray.run, daemon=True).start()
        self.root.mainloop()

    # ── 拖动 ────────────────────────────────────────────────
    def _drag_start(self, e): self._drag_x, self._drag_y = e.x, e.y
    def _drag_move(self, e):
        self.root.geometry(f"+{self.root.winfo_x() + e.x - self._drag_x}+{self.root.winfo_y() + e.y - self._drag_y}")

    def _cycle_mode(self, e):
        idx = CYCLE.index(self.mode) if self.mode in CYCLE else 0
        self.set_mode(CYCLE[(idx + 1) % len(CYCLE)])

    def _scroll_time(self, e):
        delta = 60 if e.delta > 0 else -60
        self.remaining = max(60, min(self.remaining + delta, self._defaults[self.mode]))
        self._update_display()

    # ── 窗口显示/隐藏 ──────────────────────────────────────
    def toggle_window(self):
        if self.root.state() == "withdrawn":
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        else:
            self.hide_window()

    def hide_window(self):
        self.root.withdraw()

    # ── UI ─────────────────────────────────────────────────
    def _build_ui(self):
        bg = "#1e1e1e"

        self.title_bar = tk.Frame(self.root, bg="#2a2a2a", height=28, cursor="fleur")
        self.title_bar.pack(fill=tk.X)
        self.title_lbl = tk.Label(self.title_bar, text="🍅 番茄闹钟", bg="#2a2a2a", fg="#999", font=("Microsoft YaHei UI", 9))
        self.title_lbl.pack(side=tk.LEFT, padx=10, pady=2)

        self.min_btn = tk.Label(self.title_bar, text="—", bg="#2a2a2a", fg="#999", font=("", 11), cursor="arrow")
        self.min_btn.pack(side=tk.RIGHT, padx=6, pady=2)
        self.min_btn.bind("<Button-1>", lambda e: self.hide_window())

        self.main_frame = tk.Frame(self.root, bg=bg)
        self.main_frame.pack(fill=tk.BOTH, expand=True)

        self.time_label = tk.Label(self.main_frame, text="25:00", bg=bg, fg="#e85d4a", font=("Consolas", 44, "bold"))
        self.time_label.pack(pady=(28, 2))

        self.mode_label = tk.Label(self.main_frame, text="专注", bg=bg, fg="#e85d4a", font=("Microsoft YaHei UI", 11))
        self.mode_label.pack()

        self.progress_canvas = tk.Canvas(self.main_frame, width=180, height=6, bg="#2a2a2a", highlightthickness=0, bd=0)
        self.progress_canvas.pack(pady=(14, 10))
        self.progress_bar = self.progress_canvas.create_rectangle(0, 0, 180, 6, fill="#e85d4a", width=0)

        self.btn_frame = tk.Frame(self.main_frame, bg=bg)
        self.btn_frame.pack()
        bs = {"font": ("", 13), "bd": 0, "highlightthickness": 0, "width": 3, "height": 1, "cursor": "arrow"}

        self.btn_work = tk.Label(self.btn_frame, text="25", bg="#3a2a28", fg="#e85d4a", **bs)
        self.btn_work.pack(side=tk.LEFT, padx=3)
        self.btn_work.bind("<Button-1>", lambda e: self.set_mode("work"))

        self.btn_short = tk.Label(self.btn_frame, text="5", bg="#2a3a30", fg="#4caf84", **bs)
        self.btn_short.pack(side=tk.LEFT, padx=3)
        self.btn_short.bind("<Button-1>", lambda e: self.set_mode("shortBreak"))

        self.btn_long = tk.Label(self.btn_frame, text="15", bg="#2a3a30", fg="#4caf84", **bs)
        self.btn_long.pack(side=tk.LEFT, padx=3)
        self.btn_long.bind("<Button-1>", lambda e: self.set_mode("longBreak"))

        self.stats_label = tk.Label(self.main_frame, text="", bg=bg, fg="#666", font=("Microsoft YaHei UI", 8))
        self.stats_label.pack(pady=(12, 14))

        # 点击数字区域 = 开始/暂停
        self.time_label.bind("<Button-1>", lambda e: self.toggle())
        self.time_label.configure(cursor="arrow")

    # ── 控制 ───────────────────────────────────────────────
    def set_mode(self, mode):
        if mode not in MODES: return
        self._stop_timer()
        self.mode = mode
        self.remaining = self._defaults[mode]
        self._update_display()

    def toggle(self):
        self._stop_timer() if self.running else self._start_timer()

    def reset(self):
        self._stop_timer()
        self.remaining = self._defaults[self.mode]
        self._update_display()

    def skip(self):
        self._stop_timer()
        idx = CYCLE.index(self.mode) if self.mode in CYCLE else 0
        self.set_mode(CYCLE[(idx + 1) % len(CYCLE)])

    def _start_timer(self):
        self.running = True
        self._tick_base = _time.monotonic()
        self._tick_remaining = self.remaining
        self._tick()

    def _stop_timer(self):
        self.running = False
        if self.after_id:
            self.root.after_cancel(self.after_id)
            self.after_id = None

    def _tick(self):
        if not self.running: return

        now = _time.monotonic()
        elapsed = int(now - self._tick_base)
        if elapsed == 0:
            self.after_id = self.root.after(200, self._tick)
            return

        self._tick_base += elapsed
        self._tick_remaining -= elapsed
        self.remaining = max(0, self._tick_remaining)

        if self.mode == "work": self.stats["total_seconds"] += elapsed

        if self.remaining <= 0:
            self.remaining = 0; self.running = False
            self._update_display()
            self._on_finish()
            return

        self._update_display()
        # 用 200ms 轮询，壁钟补偿，不怕漂移也不怕攒批
        self.after_id = self.root.after(200, self._tick)

    def _on_finish(self):
        self.root.bell()
        try:
            import winsound
            for f in [880, 1100, 880, 1100, 1320]: winsound.Beep(f, 100)
        except Exception:
            pass  # 非 Windows 系统无 winsound

        if self.mode == "work": self.stats["sessions"] += 1
        save_stats(self.stats)

        idx = CYCLE.index(self.mode) if self.mode in CYCLE else 0
        next_mode = CYCLE[(idx + 1) % len(CYCLE)]
        self.mode = next_mode
        self.remaining = self._defaults[next_mode]
        self._update_display()
        if next_mode in ("shortBreak", "longBreak"):
            self._start_timer()

    def _update_display(self):
        m, s = divmod(self.remaining, 60)
        total = MODES[self.mode][1]
        pct = self.remaining / total if total else 0
        color = MODES[self.mode][2]
        name = MODES[self.mode][0]

        self.time_label.config(text=f"{m:02d}:{s:02d}", fg=color)
        self.mode_label.config(text=name, fg=color)

        w = int(180 * pct)
        self.progress_canvas.coords(self.progress_bar, 0, 0, w, 6)
        self.progress_canvas.itemconfig(self.progress_bar, fill=color)

        self.btn_work.config(bg="#4a2020" if self.mode == "work" else "#3a2a28")
        self.btn_short.config(bg="#204a30" if self.mode == "shortBreak" else "#2a3a30")
        self.btn_long.config(bg="#204a30" if self.mode == "longBreak" else "#2a3a30")

        s = self.stats
        self.stats_label.config(text=f"今日 {s['sessions']} 个番茄 · 累计 {s['total_seconds'] // 60} 分钟")

        self.title_lbl.config(text="🍅 番茄闹钟 ⏳" if self.running else "🍅 番茄闹钟")

        # 切换托盘图标（预创建对象，零分配）
        try:
            self.tray.icon = self._icon_green if self.running else self._icon_red
        except Exception:
            pass

    def quit_app(self):
        self._stop_timer()
        self.tray.stop()
        self.root.destroy()


if __name__ == "__main__":
    PomodoroApp()
