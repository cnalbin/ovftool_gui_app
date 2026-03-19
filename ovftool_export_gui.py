
# -*- coding: utf-8 -*-
import base64
import json
import locale
import os
import queue
import re
import shlex
import string
import struct
import subprocess
import threading
import time
import tkinter as tk
import zlib
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from urllib.parse import quote

APP_DIR = Path(__file__).resolve().parent
CONFIG_FILE = APP_DIR / "config.json"
LOG_DIR = APP_DIR / "logs"

PROFILE_FIELDS = {
    "ovftool_path": r"C:\Program Files\VMware\VMware OVF Tool\ovftool.exe",
    "server_ip": "",
    "username": "",
    "password": "",
    "default_save_dir": "",
    "extra_args": "--noSSLVerify",
}

DEFAULT_APP_STATE = {
    "current_profile": "默认",
    "profiles": {"默认": PROFILE_FIELDS.copy()},
    "ui": {
        "vm_name": "",
        "file_name": "",
        "file_name_rule": "自定义",
        "last_save_dir": "",
        "export_type": "ova",
        "enable_compress": True,
        "compress_level": "9",
        "open_dir_after": True,
        "open_log_after": False,
    },
    "vm_name_history": [],
    "recent_exports": []
}

FILE_NAME_RULES = ["自定义", "虚拟机名", "虚拟机名_日期", "虚拟机名_日期时间"]
RECENT_EXPORT_LIMIT = 20
VM_HISTORY_LIMIT = 20


def candidate_ovftool_paths():
    envs = [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")]
    candidates = []
    for base in envs:
        if not base:
            continue
        candidates.extend([
            Path(base) / "VMware" / "VMware OVF Tool" / "ovftool.exe",
            Path(base) / "VMware" / "VMware OVF Tool" / "ovftool" / "ovftool.exe",
        ])
    for letter in string.ascii_uppercase:
        root = Path(f"{letter}:/")
        if root.exists():
            candidates.extend([
                root / "ovftool" / "ovftool.exe",
                root / "VMware OVF Tool" / "ovftool.exe",
                root / "VMware-ovftool-5.0.0-24781994-win.x86_64" / "ovftool" / "ovftool.exe",
                root / "tool" / "ovftool.exe",
                root / "tools" / "ovftool.exe",
            ])
    return candidates


def detect_ovftool_path(log_callback=None):
    checked = set()
    def log(msg):
        if log_callback:
            log_callback(msg)
    for p in candidate_ovftool_paths():
        key = str(p).lower()
        if key in checked:
            continue
        checked.add(key)
        if p.exists():
            log(f"[INFO] 检测到 ovftool：{p}")
            return str(p)
    log("[INFO] 常见安装目录未检测到，开始扫描本地磁盘，请稍候...")
    keywords = ("ovftool", "vmware")
    skip_dirs = {
        "windows", "$recycle.bin", "recovery", "system volume information",
        "msocache", "intel", "nvidia", "amd"
    }
    for letter in string.ascii_uppercase:
        root = Path(f"{letter}:/")
        if not root.exists():
            continue
        log(f"[INFO] 正在扫描磁盘 {root} ...")
        try:
            for current_root, dirs, files in os.walk(root):
                try:
                    rel = Path(current_root).relative_to(root)
                    depth = len(rel.parts)
                except Exception:
                    depth = 0
                dirs[:] = [
                    d for d in dirs
                    if d.lower() not in skip_dirs
                    and (depth < 4 or any(k in d.lower() for k in keywords))
                ]
                if any(f.lower() == "ovftool.exe" for f in files):
                    hit = str(Path(current_root) / "ovftool.exe")
                    log(f"[INFO] 检测到 ovftool：{hit}")
                    return hit
                if depth >= 5 and not any(k in current_root.lower() for k in keywords):
                    dirs[:] = []
        except Exception:
            continue
    return ""


def mask_password(pwd: str) -> str:
    return "*" * len(pwd or "")


def sanitize_filename(name: str) -> str:
    invalid = '<>:"/\\|?*'
    s = (name or "").strip()
    for ch in invalid:
        s = s.replace(ch, "_")
    s = re.sub(r"\s+", " ", s).strip().rstrip(".")
    return s


def now_str(fmt="%Y-%m-%d %H:%M:%S"):
    return time.strftime(fmt, time.localtime())


def deep_merge(base, incoming):
    if isinstance(base, dict) and isinstance(incoming, dict):
        result = dict(base)
        for k, v in incoming.items():
            result[k] = deep_merge(result.get(k), v)
        return result
    return incoming if incoming is not None else base


def load_state():
    if not CONFIG_FILE.exists():
        return json.loads(json.dumps(DEFAULT_APP_STATE))
    try:
        raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:
        return json.loads(json.dumps(DEFAULT_APP_STATE))

    if "profiles" not in raw:
        profile = PROFILE_FIELDS.copy()
        for key in PROFILE_FIELDS:
            if key in raw:
                profile[key] = raw.get(key, PROFILE_FIELDS[key])
        state = json.loads(json.dumps(DEFAULT_APP_STATE))
        state["profiles"] = {"默认": profile}
        state["current_profile"] = "默认"
        ui = state["ui"]
        ui["vm_name"] = raw.get("vm_name", "")
        ui["file_name"] = raw.get("file_name", "")
        ui["last_save_dir"] = raw.get("default_save_dir", "")
        return state

    state = deep_merge(json.loads(json.dumps(DEFAULT_APP_STATE)), raw)
    if not state["profiles"]:
        state["profiles"] = {"默认": PROFILE_FIELDS.copy()}
    if state["current_profile"] not in state["profiles"]:
        state["current_profile"] = list(state["profiles"].keys())[0]
    return state


def save_state(state):
    CONFIG_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def update_history(items, new_item, limit=20):
    value = (new_item or "").strip()
    if not value:
        return items[:limit]
    new_list = [value] + [x for x in items if x != value]
    return new_list[:limit]


def append_recent_export(state, record):
    lst = state.get("recent_exports", [])
    lst.insert(0, record)
    state["recent_exports"] = lst[:RECENT_EXPORT_LIMIT]


def _gen_icon_b64():
    """生成 48×48 ESXi 服务器机架风格图标，返回 base64 编码的 PNG 字符串。"""
    W, H = 48, 48
    BG  = (13,  24,  37, 255)   # 深海军蓝背景
    INN = (17,  34,  52, 255)   # 内部背景
    BDR = (20, 150, 207, 255)   # VMware 蓝色边框
    RCK = (24,  56,  86, 255)   # 机架主体
    RHL = (32,  76, 112, 255)   # 机架高亮
    LED = (20, 150, 207, 255)   # 在线指示灯
    DIM = (16,  78, 118, 255)   # 离线指示灯
    SLT = (15,  42,  65, 255)   # 驱动器插槽

    px = [[BG] * W for _ in range(H)]

    def box(x0, y0, x1, y1, c):
        for y in range(max(0, y0), min(H, y1)):
            for x in range(max(0, x0), min(W, x1)):
                px[y][x] = c

    box(1, 1, W - 1, H - 1, INN)
    for i in range(W):
        px[0][i] = BDR
        px[H - 1][i] = BDR
    for i in range(H):
        px[i][0] = BDR
        px[i][W - 1] = BDR
    box(1, 1, W - 1, 3, (22, 110, 165, 255))  # 顶部高亮条
    box(1, 1, 3, H - 1, (20, 120, 180, 255))  # 左侧蓝色竖条

    for i, (y0, y1) in enumerate([(7, 15), (19, 27), (31, 39)]):
        box(4, y0, W - 4, y1, RCK)
        box(4, y0, W - 4, y0 + 2, RHL)
        box(4, y1 - 1, W - 4, y1, (13, 38, 60, 255))
        for s in range(4):
            sx = 6 + s * 7
            box(sx, y0 + 3, sx + 5, y1 - 3, SLT)
        box(W - 10, y0 + 3, W - 6, y1 - 3, LED if i < 2 else DIM)

    def _chunk(tag, data):
        crc = struct.pack('>I', zlib.crc32(tag + data) & 0xFFFFFFFF)
        return struct.pack('>I', len(data)) + tag + data + crc

    raw = b''.join(
        b'\x00' + b''.join(bytes(c) for c in row)
        for row in px
    )
    png = (
        b'\x89PNG\r\n\x1a\n'
        + _chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 6, 0, 0, 0))
        + _chunk(b'IDAT', zlib.compress(raw, 9))
        + _chunk(b'IEND', b'')
    )
    return base64.b64encode(png).decode()


class ConfigDialog(tk.Toplevel):
    def __init__(self, master, state, on_saved=None, on_log=None):
        super().__init__(master)
        self.state = json.loads(json.dumps(state))
        self.on_saved = on_saved
        self.on_log = on_log
        self.title("配置")
        self.var_profile = tk.StringVar(value=self.state["current_profile"])
        self.var_ovftool = tk.StringVar()
        self.var_ip = tk.StringVar()
        self.var_user = tk.StringVar()
        self.var_pwd = tk.StringVar()
        self.var_save_dir = tk.StringVar()
        self.var_extra_args = tk.StringVar()
        self.var_detect_status = tk.StringVar(value="")
        self.var_show_pwd = tk.BooleanVar(value=False)

        self.build_ui()
        self.load_profile_values(self.state["current_profile"])
        self.apply_dialog_size()

        self.transient(master)
        self.grab_set()
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.protocol("WM_DELETE_WINDOW", self.destroy)

    def log(self, text):
        if self.on_log:
            self.on_log(text)

    def current_profile_names(self):
        return list(self.state["profiles"].keys())

    def build_ui(self):
        outer = ttk.Frame(self, padding=10)
        outer.pack(fill="both", expand=True)

        title_frame = ttk.Frame(outer)
        title_frame.pack(fill="x", pady=(0, 8))
        ttk.Label(title_frame, text="基础配置", style="Title.TLabel").pack(anchor="w")
        ttk.Label(title_frame, text="支持保存多套服务器配置，可随时切换。", style="SubTitle.TLabel").pack(anchor="w", pady=(4, 0))

        body = ttk.Frame(outer)
        body.pack(fill="both", expand=True)

        canvas = tk.Canvas(body, highlightthickness=0, borderwidth=0)
        vsb = ttk.Scrollbar(body, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=vsb.set)
        canvas.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        scroll_frame = ttk.Frame(canvas)
        canvas_window = canvas.create_window((0, 0), window=scroll_frame, anchor="nw")

        def on_frame_configure(event=None):
            canvas.configure(scrollregion=canvas.bbox("all"))

        def on_canvas_configure(event=None):
            if event:
                canvas.itemconfigure(canvas_window, width=event.width)

        def on_mousewheel(event):
            try:
                canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
            except Exception:
                pass

        def bind_mousewheel(_event=None):
            canvas.bind_all("<MouseWheel>", on_mousewheel)

        def unbind_mousewheel(_event=None):
            canvas.unbind_all("<MouseWheel>")

        scroll_frame.bind("<Configure>", on_frame_configure)
        canvas.bind("<Configure>", on_canvas_configure)
        canvas.bind("<Enter>", bind_mousewheel)
        canvas.bind("<Leave>", unbind_mousewheel)

        card = ttk.Frame(scroll_frame, style="Card.TFrame", padding=10)
        card.pack(fill="both", expand=True)

        ttk.Label(card, text="配置方案", width=14).grid(row=0, column=0, sticky="w", pady=4)
        profile_bar = ttk.Frame(card)
        profile_bar.grid(row=0, column=1, columnspan=2, sticky="ew", pady=4)
        self.cbo_profile = ttk.Combobox(profile_bar, textvariable=self.var_profile, state="readonly", values=self.current_profile_names())
        self.cbo_profile.pack(side="left", fill="x", expand=True)
        self.cbo_profile.bind("<<ComboboxSelected>>", self.on_profile_selected)
        ttk.Button(profile_bar, text="新建", command=self.create_profile).pack(side="left", padx=(8, 0))
        ttk.Button(profile_bar, text="删除", command=self.delete_profile).pack(side="left", padx=(8, 0))

        ttk.Label(card, text="OVF Tool 路径", width=14).grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(card, textvariable=self.var_ovftool).grid(row=1, column=1, sticky="ew", pady=4)
        btns = ttk.Frame(card)
        btns.grid(row=1, column=2, sticky="e", padx=(10, 0), pady=4)
        ttk.Button(btns, text="检测", command=self.on_detect_path, style="Accent.TButton").pack(side="left")
        ttk.Button(btns, text="浏览", command=self.choose_ovftool).pack(side="left", padx=(8, 0))

        ttk.Label(card, text="服务器 IP", width=14).grid(row=2, column=0, sticky="w", pady=4)
        ttk.Entry(card, textvariable=self.var_ip).grid(row=2, column=1, columnspan=2, sticky="ew", pady=4)

        ttk.Label(card, text="账号", width=14).grid(row=3, column=0, sticky="w", pady=4)
        ttk.Entry(card, textvariable=self.var_user).grid(row=3, column=1, columnspan=2, sticky="ew", pady=4)

        ttk.Label(card, text="密码", width=14).grid(row=4, column=0, sticky="w", pady=4)
        pwd_bar = ttk.Frame(card)
        pwd_bar.grid(row=4, column=1, columnspan=2, sticky="ew", pady=4)
        self.ent_pwd = ttk.Entry(pwd_bar, textvariable=self.var_pwd, show="*")
        self.ent_pwd.pack(side="left", fill="x", expand=True)
        ttk.Checkbutton(pwd_bar, text="显示密码", variable=self.var_show_pwd, command=self.toggle_pwd).pack(side="left", padx=(10, 0))

        ttk.Label(card, text="默认保存目录", width=14).grid(row=5, column=0, sticky="w", pady=4)
        ttk.Entry(card, textvariable=self.var_save_dir).grid(row=5, column=1, sticky="ew", pady=4)
        ttk.Button(card, text="浏览", command=self.choose_dir).grid(row=5, column=2, sticky="e", padx=(10, 0), pady=4)

        ttk.Label(card, text="附加参数", width=14).grid(row=6, column=0, sticky="w", pady=4)
        ttk.Entry(card, textvariable=self.var_extra_args).grid(row=6, column=1, columnspan=2, sticky="ew", pady=4)

        ttk.Label(card, text="附加参数示例：--noSSLVerify", style="Hint.TLabel").grid(row=7, column=0, columnspan=3, sticky="w", pady=(2, 4))
        ttk.Label(card, textvariable=self.var_detect_status, style="Hint.TLabel").grid(row=8, column=0, columnspan=3, sticky="w", pady=(0, 4))

        card.columnconfigure(1, weight=1)

        footer = ttk.Frame(outer)
        footer.pack(fill="x", pady=(10, 0))
        ttk.Button(footer, text="取消", command=self.destroy).pack(side="right")
        ttk.Button(footer, text="保存", command=self.on_save, style="Accent.TButton").pack(side="right", padx=(0, 8))

    def apply_dialog_size(self):
        self.update_idletasks()
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        req_w = max(820, min(980, self.winfo_reqwidth() + 30))
        req_h = min(max(620, self.winfo_reqheight() + 30), int(screen_h * 0.90))
        x = max(0, (screen_w - req_w) // 2)
        y = max(0, (screen_h - req_h) // 2)
        self.geometry(f"{req_w}x{req_h}+{x}+{y}")
        self.minsize(820, 620)

    def toggle_pwd(self):
        self.ent_pwd.configure(show="" if self.var_show_pwd.get() else "*")

    def choose_ovftool(self):
        file_path = filedialog.askopenfilename(title="选择 ovftool.exe", filetypes=[("Executable", "*.exe"), ("All Files", "*.*")])
        if file_path:
            self.var_ovftool.set(file_path)
            self.var_detect_status.set("已手动选择路径。")

    def choose_dir(self):
        folder = filedialog.askdirectory(title="选择默认保存目录")
        if folder:
            self.var_save_dir.set(folder)

    def on_detect_path(self):
        self.var_detect_status.set("正在检测本地 ovftool 路径，请稍候...")
        self.log("[INFO] 开始检测本地 ovftool 路径。")
        def worker():
            found = detect_ovftool_path(log_callback=self.log)
            def done():
                if found:
                    self.var_ovftool.set(found)
                    self.var_detect_status.set(f"检测成功：{found}")
                    messagebox.showinfo("检测结果", f"已检测到 ovftool 路径：\n{found}", parent=self)
                else:
                    self.var_detect_status.set("未检测到 ovftool，请手动配置。")
                    messagebox.showwarning("检测结果", "未检测到 ovftool，请手动配置。", parent=self)
            self.after(0, done)
        threading.Thread(target=worker, daemon=True).start()

    def load_profile_values(self, profile_name):
        profile = self.state["profiles"].get(profile_name, PROFILE_FIELDS.copy())
        self.var_ovftool.set(profile.get("ovftool_path", ""))
        self.var_ip.set(profile.get("server_ip", ""))
        self.var_user.set(profile.get("username", ""))
        self.var_pwd.set(profile.get("password", ""))
        self.var_save_dir.set(profile.get("default_save_dir", ""))
        self.var_extra_args.set(profile.get("extra_args", "--noSSLVerify"))
        self.var_detect_status.set("")

    def collect_current_profile(self):
        return {
            "ovftool_path": self.var_ovftool.get().strip(),
            "server_ip": self.var_ip.get().strip(),
            "username": self.var_user.get().strip(),
            "password": self.var_pwd.get(),
            "default_save_dir": self.var_save_dir.get().strip(),
            "extra_args": self.var_extra_args.get().strip(),
        }

    def on_profile_selected(self, event=None):
        self.load_profile_values(self.var_profile.get())

    def create_profile(self):
        name = simpledialog.askstring("新建配置方案", "请输入配置方案名称：", parent=self)
        if not name:
            return
        name = name.strip()
        if not name:
            return
        if name in self.state["profiles"]:
            messagebox.showwarning("提示", "该配置方案已存在。", parent=self)
            return
        new_profile = self.collect_current_profile()
        new_profile["server_ip"] = ""
        new_profile["username"] = ""
        new_profile["password"] = ""
        self.state["profiles"][name] = new_profile
        self.state["current_profile"] = name
        self.var_profile.set(name)
        self.cbo_profile.configure(values=self.current_profile_names())
        self.load_profile_values(name)
        self.var_detect_status.set(f"已新建配置方案：{name}，服务器IP、账号和密码已清空。")

    def delete_profile(self):
        name = self.var_profile.get()
        if len(self.state["profiles"]) <= 1:
            messagebox.showwarning("提示", "至少需要保留一套配置方案。", parent=self)
            return
        if not messagebox.askyesno("确认删除", f"确定删除配置方案“{name}”吗？", parent=self):
            return
        self.state["profiles"].pop(name, None)
        new_name = list(self.state["profiles"].keys())[0]
        self.state["current_profile"] = new_name
        self.var_profile.set(new_name)
        self.cbo_profile.configure(values=self.current_profile_names())
        self.load_profile_values(new_name)

    def on_save(self):
        name = self.var_profile.get().strip() or "默认"
        self.state["profiles"][name] = self.collect_current_profile()
        self.state["current_profile"] = name
        save_state(self.state)
        if self.on_saved:
            self.on_saved()
        self.destroy()

    def _on_destroy(self, event=None):
        if event is not None and event.widget is not self:
            return
        try:
            self.unbind_all("<MouseWheel>")
        except Exception:
            pass


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.state = load_state()
        self.title("OVF Tool 导出助手")
        self.geometry("1160x800")
        self.minsize(1080, 760)

        self.log_queue = queue.Queue()
        self.proc = None
        self.export_thread = None
        self.log_file_handle = None
        self.current_log_path = ""
        self.start_ts = None
        self.last_vm_name = self.state["ui"].get("vm_name", "")
        self.is_closing = False

        ui = self.state["ui"]
        profile_names = list(self.state["profiles"].keys())
        self.var_profile = tk.StringVar(value=self.state["current_profile"])
        self.var_vm_name = tk.StringVar(value=ui.get("vm_name", ""))
        self.var_file_name_rule = tk.StringVar(value=ui.get("file_name_rule", "自定义"))
        self.var_file_name = tk.StringVar(value=ui.get("file_name", ""))
        self.var_save_dir = tk.StringVar(value=ui.get("last_save_dir") or self.current_profile().get("default_save_dir", ""))
        self.var_export_type = tk.StringVar(value=ui.get("export_type", "ova"))
        self.var_enable_compress = tk.BooleanVar(value=ui.get("enable_compress", True))
        self.var_compress_level = tk.StringVar(value=str(ui.get("compress_level", "9")))
        self.var_open_dir_after = tk.BooleanVar(value=ui.get("open_dir_after", True))
        self.var_open_log_after = tk.BooleanVar(value=ui.get("open_log_after", False))
        self.var_progress = tk.DoubleVar(value=0)
        self.var_progress_text = tk.StringVar(value="0%")
        self.var_status = tk.StringVar(value="就绪")
        self.var_elapsed = tk.StringVar(value="耗时：00:00:00")

        self.var_vm_name.trace_add("write", self.on_vm_name_changed)
        self.var_file_name_rule.trace_add("write", self.on_rule_changed)
        self.var_enable_compress.trace_add("write", lambda *args: self.refresh_summary())
        self.var_compress_level.trace_add("write", lambda *args: self.refresh_summary())

        self.setup_style()
        self._setup_icon()
        self.build_ui(profile_names)
        self.refresh_summary()
        self.refresh_recent_exports()
        self.after(150, self.flush_log_queue)
        self.after(1000, self.refresh_elapsed)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        if not self.var_file_name.get().strip():
            self.apply_file_name_rule(force=True)

    def current_profile(self):
        return self.state["profiles"].get(self.var_profile.get(), PROFILE_FIELDS.copy())

    def setup_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("vista")
        except Exception:
            try:
                style.theme_use("clam")
            except Exception:
                pass
        default_font = ("Microsoft YaHei UI", 10)
        title_font = ("Microsoft YaHei UI", 16, "bold")
        sub_font = ("Microsoft YaHei UI", 9)
        self.option_add("*Font", default_font)
        style.configure("Title.TLabel", font=title_font)
        style.configure("SubTitle.TLabel", font=sub_font, foreground="#555555")
        style.configure("Hint.TLabel", foreground="#666666")
        style.configure("Card.TFrame", relief="solid", borderwidth=1)
        style.configure("Accent.TButton", padding=(14, 8))
        style.configure("TButton", padding=(10, 6))
        style.configure("TEntry", padding=6)
        style.configure("TLabelframe", padding=10)
        style.configure("TLabelframe.Label", font=("Microsoft YaHei UI", 10, "bold"),
                        foreground="#1496CF")
        # 进度条三状态配色
        for _name, _bg in (
            ("blue",  "#1496CF"),
            ("green", "#107c10"),
            ("red",   "#c42b1c"),
        ):
            style.configure(
                f"{_name}.Horizontal.TProgressbar",
                troughcolor="#dde4ec", background=_bg, thickness=16,
            )
        style.configure(
            "Horizontal.TProgressbar",
            troughcolor="#dde4ec", background="#1496CF", thickness=16,
        )
        # Treeview
        style.configure("Treeview", rowheight=26, font=("Microsoft YaHei UI", 9))
        style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 9, "bold"))

    # ------------------------------------------------------------------
    # 图标与背景
    # ------------------------------------------------------------------

    def _setup_icon(self):
        """从内嵌 base64 PNG 数据设置窗口图标。"""
        img = tk.PhotoImage(data=_gen_icon_b64())
        self._icon_img = img   # 防止被垃圾回收
        self.iconphoto(True, img)

    def _build_header_canvas(self):
        """创建全宽 ESXi 风格渐变标题横幅（直接挂载在根窗口）。"""
        H = 78
        c = tk.Canvas(self, height=H, highlightthickness=0, bd=0)
        c.pack(fill="x")
        self._hdr_canvas = c
        self._hdr_h = H
        c.bind("<Configure>", lambda e: self._draw_header_canvas(e.width))
        self.after(60, lambda: self._draw_header_canvas(self.winfo_width()))

    def _draw_header_canvas(self, W=0):
        """绘制渐变背景、网格纹理、服务器机架装饰与标题文字。"""
        H = self._hdr_h
        c = self._hdr_canvas
        c.delete("all")
        if W < 10:
            W = self.winfo_width()
        if W < 10:
            return

        # 渐变背景：深海军蓝(顶) → ESXi 深蓝(底)
        top_rgb = (13, 24, 37)
        bot_rgb = (20, 52, 78)
        for i in range(H):
            t = i / (H - 1)
            r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * t)
            g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * t)
            b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * t)
            c.create_line(0, i, W, i, fill=f'#{r:02x}{g:02x}{b:02x}')

        # 背景点阵纹理（极浅）
        for gx in range(30, W, 44):
            for gy in range(14, H - 8, 20):
                c.create_oval(gx - 1, gy - 1, gx + 1, gy + 1,
                              fill="#152840", outline="")

        # 右侧服务器机架装饰（窗口足够宽时才渲染）
        if W > 480:
            rx = W - 136
            for i, ys in enumerate([8, 28, 48]):
                ye = ys + 16
                c.create_rectangle(rx, ys, rx + 108, ye,
                                   fill="#18364F", outline="#1E4A6A")
                c.create_line(rx, ys + 1, rx + 108, ys + 1, fill="#22547A")
                for s in range(4):
                    sx = rx + 4 + s * 18
                    c.create_rectangle(sx, ys + 3, sx + 13, ye - 3,
                                       fill="#112A40", outline="#174060")
                led = "#1496CF" if i < 2 else "#0D6090"
                c.create_oval(rx + 92, ys + 4, rx + 104, ye - 4,
                              fill=led, outline="")
            c.create_line(rx - 14, 6, rx - 14, H - 4, fill="#1A3550")
            c.create_line(rx - 12, 6, rx - 12, H - 4, fill="#1E4468")

        # 标题文字
        c.create_text(20, H // 2 - 11,
                      text="OVF Tool 导出助手",
                      font=("Microsoft YaHei UI", 15, "bold"),
                      fill="#FFFFFF", anchor="w")
        c.create_text(20, H // 2 + 14,
                      text="ESXi / vCenter 虚拟机  OVA · OVF  导出工具",
                      font=("Microsoft YaHei UI", 9),
                      fill="#6BADD4", anchor="w")

        # 底部 VMware 蓝色强调线
        c.create_line(0, H - 1, W, H - 1, fill="#1496CF", width=2)
        # 左侧蓝色竖条
        c.create_rectangle(0, 0, 3, H, fill="#1496CF", outline="")

    def build_ui(self, profile_names):
        self._build_header_canvas()   # 全宽 ESXi 风格标题横幅

        wrapper = ttk.Frame(self, padding=14)
        wrapper.pack(fill="both", expand=True)

        top_actions = ttk.Frame(wrapper)
        top_actions.pack(fill="x", pady=(0, 12))
        ttk.Label(top_actions, text="当前配置方案：").pack(side="left")
        self.cbo_profile_main = ttk.Combobox(top_actions, textvariable=self.var_profile, state="readonly", width=18, values=profile_names)
        self.cbo_profile_main.pack(side="left")
        self.cbo_profile_main.bind("<<ComboboxSelected>>", self.on_main_profile_changed)
        ttk.Button(top_actions, text="配置", command=self.open_config, style="Accent.TButton").pack(side="left", padx=(8, 0))
        ttk.Button(top_actions, text="清空日志", command=self.clear_log).pack(side="right")

        main = ttk.Panedwindow(wrapper, orient="horizontal")
        main.pack(fill="both", expand=True)
        self.main_paned = main
        left = ttk.Frame(main)
        right = ttk.Frame(main)
        main.add(left, weight=5)
        main.add(right, weight=2)
        self.after(200, lambda: self._adjust_main_sash())

        export_card = ttk.LabelFrame(left, text="导出设置")
        export_card.pack(fill="x", pady=(0, 10))

        form = ttk.Frame(export_card)
        form.pack(fill="x")

        ttk.Label(form, text="虚拟机名称", width=12).grid(row=0, column=0, sticky="w", pady=8)
        self.cbo_vm_name = ttk.Combobox(form, textvariable=self.var_vm_name, values=self.state.get("vm_name_history", []))
        self.cbo_vm_name.grid(row=0, column=1, sticky="ew", pady=8)

        ttk.Label(form, text="文件名规则", width=12).grid(row=1, column=0, sticky="w", pady=8)
        ttk.Combobox(form, textvariable=self.var_file_name_rule, values=FILE_NAME_RULES, state="readonly", width=18).grid(row=1, column=1, sticky="w", pady=8)

        ttk.Label(form, text="保存文件名", width=12).grid(row=2, column=0, sticky="w", pady=8)
        self.ent_file_name = ttk.Entry(form, textvariable=self.var_file_name)
        self.ent_file_name.grid(row=2, column=1, sticky="ew", pady=8)

        ttk.Label(form, text="保存目录", width=12).grid(row=3, column=0, sticky="w", pady=8)
        save_row = ttk.Frame(form)
        save_row.grid(row=3, column=1, sticky="ew", pady=8)
        ttk.Entry(save_row, textvariable=self.var_save_dir).pack(side="left", fill="x", expand=True)
        ttk.Button(save_row, text="浏览", command=self.choose_main_save_dir).pack(side="left", padx=(8, 0))

        ttk.Label(form, text="导出格式", width=12).grid(row=4, column=0, sticky="w", pady=8)
        type_frame = ttk.Frame(form)
        type_frame.grid(row=4, column=1, sticky="w", pady=8)
        ttk.Radiobutton(type_frame, text="OVA", value="ova", variable=self.var_export_type).pack(side="left")
        ttk.Radiobutton(type_frame, text="OVF", value="ovf", variable=self.var_export_type).pack(side="left", padx=(20, 0))

        ttk.Label(form, text="压缩导出", width=12).grid(row=5, column=0, sticky="w", pady=8)
        compress_frame = ttk.Frame(form)
        compress_frame.grid(row=5, column=1, sticky="w", pady=8)
        ttk.Checkbutton(compress_frame, text="启用 OVF Tool 压缩", variable=self.var_enable_compress).pack(side="left")
        ttk.Label(compress_frame, text="等级").pack(side="left", padx=(16, 6))
        ttk.Combobox(compress_frame, textvariable=self.var_compress_level, state="readonly", width=5,
                     values=[str(i) for i in range(1, 10)]).pack(side="left")

        open_frame = ttk.Frame(form)
        open_frame.grid(row=6, column=1, sticky="w", pady=(4, 8))
        ttk.Checkbutton(open_frame, text="完成后打开输出目录", variable=self.var_open_dir_after).pack(side="left")
        ttk.Checkbutton(open_frame, text="完成后打开日志文件", variable=self.var_open_log_after).pack(side="left", padx=(16, 0))

        form.columnconfigure(1, weight=1)

        progress_card = ttk.LabelFrame(left, text="导出进度")
        progress_card.pack(fill="x", pady=(0, 10))
        pr = ttk.Frame(progress_card)
        pr.pack(fill="x")
        self.progress_bar = ttk.Progressbar(
            pr, orient="horizontal", mode="determinate", maximum=100,
            variable=self.var_progress, style="blue.Horizontal.TProgressbar",
        )
        self.progress_bar.pack(side="left", fill="x", expand=True)
        ttk.Label(pr, textvariable=self.var_progress_text, width=6).pack(side="left", padx=(10, 0))

        st = ttk.Frame(progress_card)
        st.pack(fill="x", pady=(8, 0))
        ttk.Label(st, text="状态：").pack(side="left")
        # 彩色状态指示点（tk.Label 方便动态改 fg）
        self.lbl_status_dot = tk.Label(
            st, text="●", fg="#aaaaaa",
            font=("Segoe UI Symbol", 10), bg="SystemButtonFace",
        )
        self.lbl_status_dot.pack(side="left", padx=(4, 4))
        ttk.Label(st, textvariable=self.var_status).pack(side="left")
        ttk.Label(st, textvariable=self.var_elapsed).pack(side="right")

        action_bar = ttk.Frame(left)
        action_bar.pack(fill="x", pady=(0, 10))
        ttk.Button(action_bar, text="开始导出", command=self.start_export, style="Accent.TButton").pack(side="left")
        ttk.Button(action_bar, text="停止", command=self.stop_export).pack(side="left", padx=(8, 0))
        ttk.Button(action_bar, text="生成命令", command=self.preview_command).pack(side="left", padx=(8, 0))

        log_card = ttk.LabelFrame(left, text="运行日志")
        log_card.pack(fill="both", expand=True)
        log_inner = ttk.Frame(log_card)
        log_inner.pack(fill="both", expand=True)
        self.txt = tk.Text(
            log_inner, wrap="none", font=("Consolas", 10), relief="flat", borderwidth=0,
            bg="#1e1e1e", fg="#cccccc",
            insertbackground="#cccccc",
            selectbackground="#264f78", selectforeground="#ffffff",
        )
        log_scroll_y = ttk.Scrollbar(log_inner, orient="vertical", command=self.txt.yview)
        log_scroll_x = ttk.Scrollbar(log_card, orient="horizontal", command=self.txt.xview)
        self.txt.configure(yscrollcommand=log_scroll_y.set, xscrollcommand=log_scroll_x.set)
        self.txt.pack(side="left", fill="both", expand=True)
        log_scroll_y.pack(side="right", fill="y")
        log_scroll_x.pack(side="bottom", fill="x")
        # 日志颜色标签（仿 VS Code 终端配色）
        self.txt.tag_configure("info",    foreground="#9cdcfe")   # 淡蓝
        self.txt.tag_configure("success", foreground="#4ec9b0")   # 青绿
        self.txt.tag_configure("error",   foreground="#f48771")   # 橙红
        self.txt.tag_configure("warn",    foreground="#dcdcaa")   # 暖黄
        self.txt.tag_configure("preview", foreground="#ce9178")   # 橙色
        self.txt.tag_configure("sep",     foreground="#3c5a72")   # 暗蓝分隔线
        self.txt.insert("end", "欢迎使用 OVF Tool 导出助手。\n", "info")
        self.txt.insert("end", "请先点击【配置】完成基础设置。\n", "info")
        self.txt.config(state="disabled")

        summary_card = ttk.LabelFrame(right, text="当前配置")
        summary_card.pack(fill="x", pady=(0, 10))
        self.lbl_summary = ttk.Label(summary_card, justify="left", wraplength=280)
        self.lbl_summary.pack(anchor="w", fill="x")

        help_card = ttk.LabelFrame(right, text="使用说明")
        help_card.pack(fill="x", pady=(0, 10))
        help_text = (
            "1. 点击【配置】维护一套或多套服务器配置。\n"
            "2. 主界面保存目录默认带出配置中的默认目录，也可临时改成其他目录。\n"
            "3. 文件名规则可自动生成导出文件名，也可以切换为自定义。\n"
            "4. 导出前会自动校验参数，并检查是否覆盖已有文件。"
        )
        ttk.Label(help_card, text=help_text, justify="left", wraplength=260).pack(anchor="w")

        recent_card = ttk.LabelFrame(right, text="最近导出记录")
        recent_card.pack(fill="both", expand=True, pady=(0, 10))
        cols = ("time", "vm", "result")
        self.tree_recent = ttk.Treeview(recent_card, columns=cols, show="headings", height=10)
        self.tree_recent.heading("time", text="时间")
        self.tree_recent.heading("vm", text="虚拟机")
        self.tree_recent.heading("result", text="结果")
        self.tree_recent.column("time", width=120, anchor="w")
        self.tree_recent.column("vm", width=100, anchor="w")
        self.tree_recent.column("result", width=60, anchor="center")
        recent_scroll = ttk.Scrollbar(recent_card, orient="vertical", command=self.tree_recent.yview)
        self.tree_recent.configure(yscrollcommand=recent_scroll.set)
        self.tree_recent.pack(side="left", fill="both", expand=True)
        recent_scroll.pack(side="right", fill="y")
        self.tree_recent.bind("<Double-1>", self.on_recent_double_click)
        # Treeview 交替行色 + 结果配色
        self.tree_recent.tag_configure("odd",     background="#f7f9fc")
        self.tree_recent.tag_configure("even",    background="#ffffff")
        self.tree_recent.tag_configure("success", foreground="#107c10")
        self.tree_recent.tag_configure("failure", foreground="#c42b1c")

        ttk.Separator(wrapper, orient="horizontal").pack(fill="x", pady=(10, 0))
        footer = ttk.Frame(wrapper)
        footer.pack(fill="x", pady=(6, 0))
        ttk.Label(footer, text="配置文件：程序目录下的 config.json", style="Hint.TLabel").pack(side="left")

        self.apply_file_name_rule(force=True)

    def _adjust_main_sash(self):
        try:
            total_w = self.main_paned.winfo_width()
            if total_w > 900:
                self.main_paned.sashpos(0, int(total_w * 0.72))
        except Exception:
            pass

    def on_main_profile_changed(self, event=None):
        name = self.var_profile.get()
        self.state["current_profile"] = name
        profile = self.current_profile()
        self.var_save_dir.set(profile.get("default_save_dir", ""))
        self.refresh_summary()
        save_state(self.state)
        self.log(f"[INFO] 已切换配置方案：{name}")

    def refresh_summary(self):
        profile = self.current_profile()
        text = (
            f"配置方案：{self.var_profile.get()}\n"
            f"OVF Tool：{profile.get('ovftool_path', '')}\n"
            f"服务器IP：{profile.get('server_ip', '')}\n"
            f"账号：{profile.get('username', '')}\n"
            f"密码：{mask_password(profile.get('password', ''))}\n"
            f"默认保存目录：{profile.get('default_save_dir', '')}\n"
            f"附加参数：{profile.get('extra_args', '')}\n"
            f"压缩导出：{'是' if self.var_enable_compress.get() else '否'}"
            f"{'（等级' + self.var_compress_level.get() + '）' if self.var_enable_compress.get() else ''}"
        )
        self.lbl_summary.config(text=text)
        self.cbo_profile_main.configure(values=list(self.state["profiles"].keys()))

    def refresh_recent_exports(self):
        for item in self.tree_recent.get_children():
            self.tree_recent.delete(item)
        for idx, rec in enumerate(self.state.get("recent_exports", [])):
            result = rec.get("result", "")
            tags = ("odd",) if idx % 2 else ("even",)
            if result == "成功":
                tags = tags + ("success",)
            elif result == "失败":
                tags = tags + ("failure",)
            self.tree_recent.insert(
                "", "end", iid=f"recent_{idx}",
                values=(rec.get("time", ""), rec.get("vm_name", ""), result),
                tags=tags,
            )

    def on_recent_double_click(self, event=None):
        item = self.tree_recent.focus()
        if not item:
            return
        try:
            idx = int(item.split("_")[-1])
            rec = self.state.get("recent_exports", [])[idx]
        except Exception:
            return
        path = rec.get("output_path", "")
        if path and Path(path).exists():
            try:
                os.startfile(str(Path(path).parent))
            except Exception:
                pass

    def open_config(self):
        dlg = ConfigDialog(self, self.state, on_saved=self.on_config_saved, on_log=self.log)
        self.wait_window(dlg)

    def on_config_saved(self):
        self.state = load_state()
        self.var_profile.set(self.state["current_profile"])
        self.var_save_dir.set(self.current_profile().get("default_save_dir", ""))
        self.refresh_summary()
        self.log("[INFO] 配置已保存。")

    def choose_main_save_dir(self):
        folder = filedialog.askdirectory(title="选择保存目录", initialdir=self.var_save_dir.get().strip() or self.current_profile().get("default_save_dir", ""))
        if folder:
            self.var_save_dir.set(folder)

    def append_log(self, text):
        self.txt.config(state="normal")
        low = text.lower()
        if "[success]" in low or "导出完成" in low:
            tag = "success"
        elif "[error]" in low or ("失败" in low and "[info]" not in low):
            tag = "error"
        elif "[warn]" in low:
            tag = "warn"
        elif "[preview]" in low:
            tag = "preview"
        elif "[info]" in low:
            tag = "info"
        elif text.strip().startswith("="):
            tag = "sep"
        else:
            tag = ""
        self.txt.insert("end", text, tag)
        self.txt.see("end")
        self.txt.config(state="disabled")
        if self.log_file_handle:
            try:
                self.log_file_handle.write(text)
                self.log_file_handle.flush()
            except Exception:
                pass

    def log(self, text):
        self.log_queue.put(text if text.endswith("\n") else text + "\n")

    def flush_log_queue(self):
        self._flush_log_queue()
        self.after(150, self.flush_log_queue)

    def _flush_log_queue(self):
        while True:
            try:
                item = self.log_queue.get_nowait()
            except queue.Empty:
                break
            self.append_log(item)

    def clear_log(self):
        self.txt.config(state="normal")
        self.txt.delete("1.0", "end")
        self.txt.config(state="disabled")

    def refresh_elapsed(self):
        if self.start_ts:
            sec = int(time.time() - self.start_ts)
            mm, ss = divmod(sec, 60)
            hh, mm = divmod(mm, 60)
            self.var_elapsed.set(f"耗时：{hh:02d}:{mm:02d}:{ss:02d}")
        else:
            self.var_elapsed.set("耗时：00:00:00")
        self.after(1000, self.refresh_elapsed)

    def set_progress(self, value):
        value = max(0.0, min(100.0, float(value)))
        self.var_progress.set(value)
        self.var_progress_text.set(f"{int(value)}%")

    def set_status(self, text):
        self.var_status.set(text)
        if "完成" in text or "成功" in text:
            dot_color, bar_style = "#4ec9b0", "green.Horizontal.TProgressbar"
        elif "失败" in text or "异常" in text or "未找到" in text:
            dot_color, bar_style = "#f48771", "red.Horizontal.TProgressbar"
        elif "正在" in text or "导出" in text:
            dot_color, bar_style = "#1496CF", "blue.Horizontal.TProgressbar"
        else:
            dot_color, bar_style = "#aaaaaa", "blue.Horizontal.TProgressbar"
        if hasattr(self, "lbl_status_dot"):
            self.lbl_status_dot.configure(fg=dot_color)
        if hasattr(self, "progress_bar"):
            self.progress_bar.configure(style=bar_style)

    def on_rule_changed(self, *args):
        self.apply_file_name_rule(force=True)

    def apply_file_name_rule(self, force=False):
        rule = self.var_file_name_rule.get()
        vm_name = sanitize_filename(self.var_vm_name.get())
        current = self.var_file_name.get().strip()
        generated = ""
        if rule == "虚拟机名":
            generated = vm_name
        elif rule == "虚拟机名_日期":
            generated = f"{vm_name}_{time.strftime('%Y%m%d')}" if vm_name else ""
        elif rule == "虚拟机名_日期时间":
            generated = f"{vm_name}_{time.strftime('%Y%m%d_%H%M%S')}" if vm_name else ""

        if rule == "自定义":
            self.ent_file_name.configure(state="normal")
            return

        self.ent_file_name.configure(state="readonly")
        if force or (not current or current == sanitize_filename(self.last_vm_name) or current.startswith(sanitize_filename(self.last_vm_name) + "_")):
            self.var_file_name.set(generated)

    def on_vm_name_changed(self, *args):
        self.cbo_vm_name.configure(values=self.state.get("vm_name_history", []))
        self.apply_file_name_rule(force=True)
        self.last_vm_name = self.var_vm_name.get().strip()

    def safe_after(self, func, *args, allow_when_closing=False):
        if self.is_closing and not allow_when_closing:
            return
        try:
            self.after(0, lambda: func(*args))
        except tk.TclError:
            pass

    def profile_to_source(self, profile, vm_name):
        username = quote(profile.get("username", ""), safe="")
        password = quote(profile.get("password", ""), safe="")
        vm_name = quote(vm_name, safe="")
        return f"vi://{username}:{password}@{profile.get('server_ip', '')}/{vm_name}"

    def get_output_path(self, confirm_overwrite=False):
        profile = self.current_profile()
        errors = []
        ovftool_path = profile.get("ovftool_path", "").strip()
        vm_name = self.var_vm_name.get().strip()
        file_name = sanitize_filename(self.var_file_name.get().strip() or vm_name)
        save_dir = self.var_save_dir.get().strip() or profile.get("default_save_dir", "").strip()
        export_type = self.var_export_type.get()

        if not ovftool_path:
            errors.append("请先配置 ovftool.exe 路径。")
        elif not Path(ovftool_path).exists():
            errors.append(f"找不到 ovftool.exe：{ovftool_path}")

        if not profile.get("server_ip", "").strip():
            errors.append("请先配置服务器IP。")
        if not profile.get("username", "").strip():
            errors.append("请先配置账号。")
        if not vm_name:
            errors.append("请填写要导出的虚拟机名称。")
        if not file_name:
            errors.append("请填写保存文件名。")
        if file_name != (self.var_file_name.get().strip() or vm_name):
            self.var_file_name.set(file_name)
        if not save_dir:
            errors.append("请填写保存目录。")
        else:
            try:
                Path(save_dir).mkdir(parents=True, exist_ok=True)
            except Exception as e:
                errors.append(f"保存目录不可用：{e}")

        if errors:
            raise ValueError("\n".join(errors))

        out_path = str(Path(save_dir) / f"{file_name}.{export_type}")
        if confirm_overwrite and Path(out_path).exists():
            if not messagebox.askyesno("覆盖确认", f"目标文件已存在：\n{out_path}\n\n是否覆盖？", parent=self):
                raise RuntimeError("用户取消覆盖。")
        return out_path

    def build_command(self, confirm_overwrite=False):
        profile = self.current_profile()
        out_path = self.get_output_path(confirm_overwrite=confirm_overwrite)
        vm_name = self.var_vm_name.get().strip()
        source = self.profile_to_source(profile, vm_name)
        cmd = [profile.get("ovftool_path", "").strip()]
        extra_args = profile.get("extra_args", "").strip()
        if extra_args:
            try:
                parsed_args = shlex.split(extra_args, posix=False)
            except ValueError as e:
                raise ValueError(f"附加参数格式不正确：{e}") from e
            for arg in parsed_args:
                if len(arg) >= 2 and arg[0] == arg[-1] and arg[0] in {'"', "'"}:
                    arg = arg[1:-1]
                cmd.append(arg)

        if self.var_enable_compress.get():
            level = str(self.var_compress_level.get() or "9").strip()
            if level not in {str(i) for i in range(1, 10)}:
                level = "9"
            has_compress = any(str(arg).startswith("--compress=") for arg in cmd[1:])
            if not has_compress:
                cmd.append(f"--compress={level}")

        cmd.extend([source, out_path])
        return cmd, out_path

    def preview_command(self):
        try:
            cmd, _ = self.build_command(confirm_overwrite=False)
            safe_cmd = cmd.copy()
            if len(safe_cmd) >= 2 and safe_cmd[-2].startswith("vi://"):
                src = safe_cmd[-2]
                left, right = src.split("://", 1)
                creds, tail = right.split("@", 1)
                if ":" in creds:
                    user, _pwd = creds.split(":", 1)
                    src = f"{left}://{user}:******@{tail}"
                safe_cmd[-2] = src
            self.log("[PREVIEW] " + subprocess.list2cmdline(safe_cmd))
            self.set_status("命令已生成")
        except RuntimeError:
            pass
        except Exception as e:
            messagebox.showerror("提示", str(e), parent=self)

    def prepare_log_file(self, vm_name):
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        log_name = f"{sanitize_filename(vm_name)}_{ts}.log"
        self.current_log_path = str(LOG_DIR / log_name)
        self.log_file_handle = open(self.current_log_path, "w", encoding="utf-8", newline="")
        self.log_file_handle.write(f"[INFO] 日志开始时间：{now_str()}\n")
        self.log_file_handle.flush()

    def close_log_file(self):
        if self.log_file_handle:
            try:
                self.log_file_handle.close()
            except Exception:
                pass
        self.log_file_handle = None

    def finalize_log_file(self):
        self._flush_log_queue()
        self.close_log_file()

    def finalize_export_cleanup(self):
        self.refresh_recent_exports()
        self.finalize_log_file()

    def start_export(self):
        if self.proc and self.proc.poll() is None:
            messagebox.showwarning("提示", "当前已有导出任务正在运行。", parent=self)
            return
        try:
            cmd, out_path = self.build_command(confirm_overwrite=True)
        except RuntimeError:
            return
        except Exception as e:
            messagebox.showerror("提示", str(e), parent=self)
            return

        vm_name = self.var_vm_name.get().strip()
        self.state["vm_name_history"] = update_history(self.state.get("vm_name_history", []), vm_name, VM_HISTORY_LIMIT)
        self.cbo_vm_name.configure(values=self.state["vm_name_history"])
        self.state["current_profile"] = self.var_profile.get()
        self.state["ui"].update({
            "vm_name": vm_name,
            "file_name": self.var_file_name.get().strip(),
            "file_name_rule": self.var_file_name_rule.get(),
            "last_save_dir": self.var_save_dir.get().strip(),
            "export_type": self.var_export_type.get(),
            "enable_compress": self.var_enable_compress.get(),
            "compress_level": self.var_compress_level.get(),
            "open_dir_after": self.var_open_dir_after.get(),
            "open_log_after": self.var_open_log_after.get(),
        })
        save_state(self.state)

        self.prepare_log_file(vm_name)
        self.set_progress(0)
        self.set_status("正在导出...")
        self.start_ts = time.time()
        self.log("=" * 72)
        self.log("[INFO] 开始导出...")
        self.log(f"[INFO] 配置方案：{self.var_profile.get()}")
        self.log(f"[INFO] 输出文件：{out_path}")
        self.log(f"[INFO] 日志文件：{self.current_log_path}")
        profile_name = self.var_profile.get()
        open_dir_after = self.var_open_dir_after.get()
        open_log_after = self.var_open_log_after.get()
        log_path = self.current_log_path

        def worker():
            result = "失败"
            try:
                output_encoding = locale.getpreferredencoding(False) or "utf-8"
                self.proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding=output_encoding,
                    errors="replace",
                    universal_newlines=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                )

                progress_re = re.compile(r"(\d{1,3})\s*%")
                for line in self.proc.stdout:
                    clean = line.rstrip("\r\n")
                    self.log(clean)
                    m = progress_re.search(clean)
                    if m:
                        pct = max(0, min(100, int(m.group(1))))
                        self.safe_after(self.set_progress, pct)

                rc = self.proc.wait()
                if rc == 0:
                    result = "成功"
                    self.safe_after(self.set_progress, 100)
                    self.safe_after(self.set_status, "导出完成")
                    self.log("[SUCCESS] 导出完成。")
                    if not self.is_closing:
                        self.safe_after(
                            messagebox.showinfo,
                            "导出完成",
                            f"导出成功。\n\n输出文件：\n{out_path}",
                        )
                        if open_dir_after:
                            try:
                                os.startfile(str(Path(out_path).parent))
                            except Exception:
                                pass
                        if open_log_after and log_path:
                            try:
                                os.startfile(log_path)
                            except Exception:
                                pass
                else:
                    self.safe_after(self.set_status, f"导出失败（返回码 {rc}）")
                    self.log(f"[ERROR] 导出失败，返回码：{rc}")
                    if not self.is_closing:
                        self.safe_after(
                            messagebox.showerror,
                            "导出失败",
                            f"导出失败，返回码：{rc}\n\n可查看运行日志和日志文件定位问题。",
                        )
            except FileNotFoundError:
                self.safe_after(self.set_status, "未找到 ovftool")
                self.log("[ERROR] 未找到 ovftool.exe，请检查配置。")
                if not self.is_closing:
                    self.safe_after(messagebox.showerror, "导出失败", "未找到 ovftool.exe，请检查配置。")
            except Exception as ex:
                self.safe_after(self.set_status, "导出异常")
                self.log(f"[ERROR] {ex}")
                if not self.is_closing:
                    self.safe_after(messagebox.showerror, "导出失败", f"出现异常：\n{ex}")
            finally:
                self.proc = None
                self.start_ts = None
                rec = {
                    "time": now_str(),
                    "profile": profile_name,
                    "vm_name": vm_name,
                    "output_path": out_path,
                    "log_path": log_path,
                    "result": result,
                }
                append_recent_export(self.state, rec)
                save_state(self.state)
                self.safe_after(self.finalize_export_cleanup, allow_when_closing=True)

        self.export_thread = threading.Thread(target=worker, daemon=True)
        self.export_thread.start()

    def stop_export(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.set_status("已发送停止信号")
                self.log("[INFO] 已发送停止信号。")
            except Exception as e:
                self.log(f"[ERROR] 停止失败：{e}")
        else:
            self.log("[INFO] 当前没有运行中的任务。")

    def on_close(self):
        if self.is_closing:
            return

        if self.proc and self.proc.poll() is None:
            if not messagebox.askyesno("确认退出", "当前导出任务仍在运行，是否停止任务并退出？", parent=self):
                return
            self.is_closing = True
            self.stop_export()
            self.set_status("正在退出，等待导出任务结束...")
            self.log("[INFO] 正在退出，等待导出任务结束。")
            self.after(200, self._poll_export_before_destroy)
            return

        self.is_closing = True
        self._destroy_after_export()

    def _poll_export_before_destroy(self):
        thread = self.export_thread
        if thread and thread.is_alive():
            try:
                self.after(200, self._poll_export_before_destroy)
            except tk.TclError:
                pass
            return
        self._destroy_after_export()

    def _destroy_after_export(self):
        self.state["current_profile"] = self.var_profile.get()
        self.state["ui"].update({
            "vm_name": self.var_vm_name.get().strip(),
            "file_name": self.var_file_name.get().strip(),
            "file_name_rule": self.var_file_name_rule.get(),
            "last_save_dir": self.var_save_dir.get().strip(),
            "export_type": self.var_export_type.get(),
            "enable_compress": self.var_enable_compress.get(),
            "compress_level": self.var_compress_level.get(),
            "open_dir_after": self.var_open_dir_after.get(),
            "open_log_after": self.var_open_log_after.get(),
        })
        save_state(self.state)
        self.finalize_log_file()
        try:
            self.destroy()
        except tk.TclError:
            pass


if __name__ == "__main__":
    App().mainloop()
