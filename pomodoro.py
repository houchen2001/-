#!/usr/bin/env python3
"""终端番茄闹钟 — 专注 25min / 短休 5min / 长休 15min
   运行：python pomodoro.py"""

import sys
import os
import time
import json
import signal
import threading
import platform
from datetime import date

# ═══════════════════════════════════════════════════════════════
# 跨平台非阻塞按键
# ═══════════════════════════════════════════════════════════════

IS_WIN = platform.system() == "Windows"

if IS_WIN:
    import msvcrt
    def setup_keyboard(): pass
    def restore_keyboard(): pass
    def get_key():
        if msvcrt.kbhit():
            ch = msvcrt.getch()
            if ch == b"\xe0":
                return msvcrt.getch().decode("utf-8", "ignore")
            try:
                return ch.decode("utf-8")
            except UnicodeDecodeError:
                return ""
        return ""
else:
    import termios
    import tty
    import select
    _orig_term = None

    def setup_keyboard():
        global _orig_term
        fd = sys.stdin.fileno()
        _orig_term = termios.tcgetattr(fd)
        tty.setraw(fd)

    def restore_keyboard():
        if _orig_term is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, _orig_term)

    def get_key():
        if select.select([sys.stdin], [], [], 0)[0]:
            return sys.stdin.read(1)
        return ""

# ═══════════════════════════════════════════════════════════════
# 常量
# ═══════════════════════════════════════════════════════════════

MODES = {
    "work":       ("专注",   25 * 60),
    "shortBreak": ("短休息",  5 * 60),
    "longBreak":  ("长休息", 15 * 60),
}
CYCLE = ["work", "shortBreak", "work", "shortBreak", "work", "shortBreak", "work", "longBreak"]

DATA_DIR = os.path.expanduser("~/.pomodoro")
DATA_FILE = os.path.join(DATA_DIR, "stats.json")

# ═══════════════════════════════════════════════════════════════
# ANSI 样式
# ═══════════════════════════════════════════════════════════════

class C:
    RESET = "\033[0m"
    BOLD  = "\033[1m"
    DIM   = "\033[2m"
    RED   = "\033[38;5;203m"
    GREEN = "\033[38;5;114m"
    GRAY  = "\033[38;5;243m"
    HIDE_CURSOR  = "\033[?25l"
    SHOW_CURSOR  = "\033[?25h"
    CLEAR = "\033[2J\033[H"

def make_bar(pct, width=36):
    """由红到绿的渐变进度条"""
    fill = int(pct * width)
    bar = ""
    for i in range(width):
        if i < fill:
            t = i / max(width - 1, 1)
            # 红色(196) → 黄色(226) → 绿色(46)
            if t < 0.5:
                code = 196 + int(t * 2 * (226 - 196))
            else:
                code = 226 + int((t - 0.5) * 2 * (46 - 226))
            bar += f"\033[38;5;{code}m█"
        else:
            bar += f"{C.DIM}░"
    return bar + C.RESET

# ═══════════════════════════════════════════════════════════════
# 数据持久化
# ═══════════════════════════════════════════════════════════════

def load_stats():
    try:
        with open(DATA_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"sessions": 0, "total_seconds": 0, "date": ""}

def save_stats(s):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(DATA_FILE, "w") as f:
        json.dump(s, f)

def reset_daily(s):
    today = date.today().isoformat()
    if s["date"] != today:
        s["sessions"] = 0
        s["total_seconds"] = 0
        s["date"] = today
        save_stats(s)
    return s

# ═══════════════════════════════════════════════════════════════
# 声音 & 通知
# ═══════════════════════════════════════════════════════════════

def play_alarm():
    """终端响铃 + Windows 系统蜂鸣"""
    sys.stdout.write("\a"); sys.stdout.flush()
    if IS_WIN:
        try:
            import winsound
            for freq in [880, 1100, 880, 1100, 1320]:
                winsound.Beep(freq, 120)
                time.sleep(0.06)
        except Exception:
            pass

def system_notify(title, body):
    try:
        if platform.system() == "Darwin":
            os.system(f"""osascript -e 'display notification "{body}" with title "{title}"' &""")
        elif platform.system() == "Linux":
            os.system(f'notify-send "{title}" "{body}" 2>/dev/null &')
    except Exception:
        pass

# ═══════════════════════════════════════════════════════════════
# 渲染
# ═══════════════════════════════════════════════════════════════

BIG = {
    "0": [" ███ ", "█  ██", "█ █ █", "██  █", " ███ "],
    "1": ["  █  ", " ██  ", "  █  ", "  █  ", " ███ "],
    "2": [" ███ ", "   ██", " ███ ", "█    ", "█████"],
    "3": [" ███ ", "   ██", " ███ ", "   ██", " ███ "],
    "4": ["█  █ ", "█  █ ", "█████", "   █ ", "   █ "],
    "5": ["████ ", "█    ", "████ ", "   ██", "████ "],
    "6": [" ███ ", "█    ", "████ ", "█  ██", " ███ "],
    "7": ["█████", "   █ ", "  █  ", " █   ", "█    "],
    "8": [" ███ ", "█  ██", " ███ ", "█  ██", " ███ "],
    "9": [" ███ ", "█  ██", " ████", "   █ ", " ███ "],
    ":": ["     ", "  █  ", "     ", "  █  ", "     "],
}

FRAMES = ["◷", "◶", "◵", "◴"]  # 旋转动画

def draw(state, stats):
    mode_name, total = MODES[state["mode"]]
    remaining = state["remaining"]
    pct = remaining / total if total else 0
    m, s = divmod(remaining, 60)
    time_str = f"{m:02d}:{s:02d}"
    color = C.RED if state["mode"] == "work" else C.GREEN

    # 旋转指示器
    spinner = FRAMES[int(time.time() * 4) % 4] if state["running"] else "○"

    out = []
    out.append(C.CLEAR)
    out.append("")
    out.append(f"  {C.BOLD}{spinner}  {color}终端番茄闹钟{C.RESET}")
    out.append("")

    # 大号数字
    for row in range(5):
        line = "   "
        for ch in time_str:
            line += BIG.get(ch, ["?"] * 5)[row] + " "
        line = line.replace("█", f"{color}█{C.RESET}")
        out.append(line)
    out.append("")

    # 渐变进度条
    bar = make_bar(pct)
    out.append(f"    {bar}  {int(pct * 100)}%")
    out.append("")

    # 状态行
    if state["running"]:
        status = f"▶ 正在{mode_name}"
    else:
        status = "○ 等待开始"
    out.append(f"    {C.BOLD}{status}{C.RESET}")

    out.append("")
    out.append(f"    {C.GRAY}今日番茄: {stats['sessions']} 个  "
               f"累计专注: {stats['total_seconds'] // 60} 分钟{C.RESET}")
    out.append("")
    out.append(f"    {C.DIM}[空格]开始/暂停  [R]重置  [S]跳过  "
               f"[1]专注 [2]短休 [3]长休  [Q]退出{C.RESET}")

    sys.stdout.write("\n".join(out))
    sys.stdout.flush()

# ═══════════════════════════════════════════════════════════════
# 主循环
# ═══════════════════════════════════════════════════════════════

def main():
    setup_keyboard()
    stats = reset_daily(load_stats())

    state = {
        "mode": "work",
        "remaining": MODES["work"][1],
        "running": False,
    }

    # 共享按键缓冲区
    key_buf = []
    key_lock = threading.Lock()

    def key_reader():
        while not stop_flag.is_set():
            ch = get_key()
            if ch:
                with key_lock:
                    key_buf.append(ch)
            time.sleep(0.02)

    stop_flag = threading.Event()
    reader_t = threading.Thread(target=key_reader, daemon=True)
    reader_t.start()

    # 信号处理
    def on_exit():
        restore_keyboard()
        sys.stdout.write(C.SHOW_CURSOR + C.CLEAR)
        sys.stdout.flush()
        print("👋 番茄闹钟已退出，今日加油！")
        sys.exit(0)

    signal.signal(signal.SIGINT, lambda *_: on_exit())

    try:
        sys.stdout.write(C.HIDE_CURSOR)
        sys.stdout.flush()

        last_tick = time.time()
        draw(state, stats)

        while True:
            now = time.time()

            # 读取按键
            with key_lock:
                ch = key_buf.pop(0) if key_buf else ""

            # 计时（精确到秒）
            if state["running"] and now - last_tick >= 1.0:
                elapsed = int(now - last_tick)
                state["remaining"] = max(0, state["remaining"] - elapsed)
                last_tick += elapsed
                if state["mode"] == "work":
                    stats["total_seconds"] += elapsed

                # 计时结束
                if state["remaining"] <= 0:
                    state["remaining"] = 0
                    state["running"] = False

                    # 播放提示
                    play_alarm()
                    if state["mode"] == "work":
                        stats["sessions"] += 1
                        system_notify("番茄完成！", "休息一下吧～")
                    else:
                        system_notify("休息结束！", "准备下一个番茄～")

                    save_stats(stats)

                    # 切换到下一模式
                    idx = CYCLE.index(state["mode"]) if state["mode"] in CYCLE else 0
                    next_mode = CYCLE[(idx + 1) % len(CYCLE)]
                    state["mode"] = next_mode
                    state["remaining"] = MODES[next_mode][1]

                    # 休息自动开始
                    if next_mode in ("shortBreak", "longBreak"):
                        state["running"] = True
                        last_tick = time.time()

                draw(state, stats)

            # 处理按键
            if ch:
                q = ch.lower()
                if q == "q":
                    on_exit()
                elif q == " ":
                    state["running"] = not state["running"]
                    last_tick = time.time()
                elif q == "r":
                    state["running"] = False
                    state["remaining"] = MODES[state["mode"]][1]
                elif q == "s":
                    idx = CYCLE.index(state["mode"]) if state["mode"] in CYCLE else 0
                    next_mode = CYCLE[(idx + 1) % len(CYCLE)]
                    state["mode"] = next_mode
                    state["remaining"] = MODES[next_mode][1]
                    state["running"] = False
                elif q == "1":
                    state["mode"] = "work"
                    state["remaining"] = MODES["work"][1]
                    state["running"] = False
                elif q == "2":
                    state["mode"] = "shortBreak"
                    state["remaining"] = MODES["shortBreak"][1]
                    state["running"] = False
                elif q == "3":
                    state["mode"] = "longBreak"
                    state["remaining"] = MODES["longBreak"][1]
                    state["running"] = False
                draw(state, stats)

            time.sleep(0.04)

    finally:
        restore_keyboard()
        sys.stdout.write(C.SHOW_CURSOR + C.CLEAR)
        sys.stdout.flush()

if __name__ == "__main__":
    main()
