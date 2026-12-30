#!/usr/bin/env python3.12
# ディスク構成情報表示ツール(読み取り専用)

import re
import subprocess
import tkinter as tk
from tkinter import ttk, messagebox


# フォント設定
FONT_HEADING = ("IPAPGothic", 12)
FONT_NORMAL = ("IPAGothic", 12)
FONT_BUTTON = ("IPAPGothic", 12)

# 背景色
BG_COLOR = "#f6f6f6"

# 特権処理Helper
PRIVILEGED_HELPER = "/usr/local/sbin/diskutility_sudo.tcsh"

# パーティション図の色
COLORS = {
    "free": "#E5E7EB",
    "swap": "#6FA8DC",
    "zfs": "#65A887",
    "efi": "#D6A84B",
    "boot": "#D6A84B",
    "ufs": "#8E7CC3",
    "other": "#7F9DB9",
}


def command(args, timeout=15):
    """外部コマンド実行"""

    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout
        )

        return result.returncode, result.stdout, result.stderr

    except FileNotFoundError:
        return 127, "", f"コマンドが見つかりません: {args[0]}"

    except subprocess.TimeoutExpired:
        return 124, "", "コマンドがタイムアウトしました"



def privileged_command(args, timeout=15, binary=False):
    """sudo_helper.tcsh経由で特権処理を実行"""

    try:
        result = subprocess.run(
            ["sudo", "-n", PRIVILEGED_HELPER] + list(args),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=not binary,
            timeout=timeout
        )

        return result.returncode, result.stdout, result.stderr

    except FileNotFoundError:
        empty = b"" if binary else ""
        return 127, empty, "sudoまたはdiskutility_sudo.tcshが見つかりません"

    except subprocess.TimeoutExpired:
        empty = b"" if binary else ""
        return 124, empty, "特権処理がタイムアウトしました"


def human_size(size):
    """バイト数を読みやすい単位に変換"""

    value = float(size)

    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):

        if value < 1024 or unit == "PB":

            if unit == "B":
                return f"{int(value):,} {unit}"

            return f"{value:.2f} {unit}"

        value /= 1024

    return f"{value:.2f} PB"


# --------------------------------------------------
# SMART情報
# --------------------------------------------------

def parse_smart_info(output):
    """smartctl -i の出力から表示項目を取得"""

    info = {
        "model": "-",
        "serial": "-",
        "capacity": "-",
        "sector_sizes": "-",
        "rotation_rate": "-",
        "form_factor": "-",
        "interface_version": "-",
    }

    patterns = {
        "model": (
            r"(?m)^\s*(?:Device Model|Model Number):\s*(.+)$"
        ),
        "serial": (
            r"(?m)^\s*Serial Number:\s*(.+)$"
        ),
        "sector_sizes": (
            r"(?m)^\s*Sector Sizes?:\s*(.+)$"
        ),
        "rotation_rate": (
            r"(?m)^\s*Rotation Rate:\s*(.+)$"
        ),
        "form_factor": (
            r"(?m)^\s*Form Factor:\s*(.+)$"
        ),
        "interface_version": (
            r"(?m)^\s*(?:SATA Version is|NVMe Version):\s*(.+)$"
        ),
    }

    for key, pattern in patterns.items():
        match = re.search(pattern, output, re.IGNORECASE)
        if match:
            info[key] = match.group(1).strip()

    # NVMeではNamespaceのFormatted LBA Sizeをセクタサイズとして表示
    if info["sector_sizes"] == "-":
        match = re.search(
            r"(?m)^\s*Namespace\s+\d+\s+Formatted LBA Size:\s*(.+)$",
            output,
            re.IGNORECASE
        )
        if match:
            info["sector_sizes"] = match.group(1).strip()

    # SATAのUser CapacityとNVMeのTotal NVM Capacityを取得
    match = re.search(
        r"(?m)^\s*(?:User Capacity|Total NVM Capacity):\s*([\d,]+)",
        output,
        re.IGNORECASE
    )
    if match:
        capacity = int(match.group(1).replace(",", ""))
        info["capacity"] = human_size(capacity)

    return info


def get_nvme_controllers():
    """Helper経由でsmartctlが認識したNVMeコントローラー一覧を取得"""

    rc, output, error = privileged_command(
        ["smartctl-scan"],
        timeout=8
    )

    controllers = []

    for line in output.splitlines():
        match = re.match(
            r"^\s*/dev/(nvme[0-9]+)\s+-d\s+nvme\b",
            line
        )

        if match:
            controllers.append(match.group(1))

    return controllers


def get_smart_info(device, ident="-", descr="-"):
    """Helper経由でsmartctlからディスク情報を取得"""

    empty_info = {
        "model": "-",
        "serial": "-",
        "capacity": "-",
        "sector_sizes": "-",
        "rotation_rate": "-",
        "form_factor": "-",
        "interface_version": "-",
    }

    # NVMeのnamespace (ndaN) はsmartctlで直接取得できないため、
    # smartctlが認識したNVMeコントローラーから対象ディスクを特定する
    if device.startswith("nda"):

        for controller in get_nvme_controllers():

            rc, output, error = privileged_command(
                ["smartctl-info", controller, "nvme"],
                timeout=8
            )

            info = parse_smart_info(output + "\n" + error)

            # GEOMのident (シリアル番号) と照合する
            if ident != "-" and info["serial"] == ident:
                return info

        return empty_info

    # USB接続デバイスは自動判定を優先
    if device.startswith("da"):
        modes = ["auto", "sat"]
    else:
        modes = ["auto"]

    for mode in modes:

        rc, output, error = privileged_command(
            ["smartctl-info", device, mode],
            timeout=8
        )

        text = output + "\n" + error
        info = parse_smart_info(text)

        # 取得できた項目があれば、その結果を使用
        if any(value != "-" for value in info.values()):
            return info

    return empty_info


# --------------------------------------------------
# GEOM情報
# --------------------------------------------------

def get_disks():
    """GEOMから接続ディスク一覧を取得"""

    rc, output, error = command(
        ["geom", "disk", "list"]
    )

    if rc != 0:
        raise RuntimeError(error or output)

    disks = []

    blocks = re.split(
        r"(?m)^Geom name:\s*",
        output
    )

    for block in blocks[1:]:

        match = re.match(r"([^\s]+)", block)

        if not match:
            continue

        name = match.group(1)

        def get_field(pattern, default="-"):

            result = re.search(
                pattern,
                block,
                re.MULTILINE
            )

            if not result:
                return default

            value = result.group(1).strip()

            # GEOMがNULL値を返した場合は未設定値として扱う
            if value.upper() in ("", "NULL", "<NULL>", "(NULL)"):
                return default

            return value

        media = re.search(
            r"(?m)^\s*Mediasize:\s*(\d+)",
            block
        )

        sector = get_field(
            r"^[ \t]*Sectorsize:[ \t]*([^\r\n]*)$"
        )

        stripesize = get_field(
            r"^[ \t]*Stripesize:[ \t]*([^\r\n]*)$"
        )

        rotationrate = get_field(
            r"^[ \t]*rotationrate:[ \t]*([^\r\n]*)$"
        )

        disks.append({
            "name": name,
            "bytes": int(media.group(1)) if media else 0,
            "sectorsize": sector,
            "stripesize": stripesize,
            "descr": get_field(
                r"^[ \t]*descr:[ \t]*([^\r\n]*)$"
            ),
            "ident": get_field(
                r"^[ \t]*ident:[ \t]*([^\r\n]*)$"
            ),
            "rotationrate": rotationrate,
        })

    return disks


# --------------------------------------------------
# パーティション情報
# --------------------------------------------------

def get_partitions(disk):
    """gpartからパーティションタイプとラベルを取得"""

    # -p はprovider名を表示し、パーティションタイプを残す
    rc, output, error = command(
        ["gpart", "show", "-p", disk]
    )

    if rc != 0:
        return None, 0, [], error

    # -lp はprovider名の代わりにラベルを表示する
    label_rc, label_output, label_error = command(
        ["gpart", "show", "-lp", disk]
    )

    scheme = "-"
    total_sectors = 0
    parts = []

    header_re = re.compile(
        r"^\s*=>\s+(\d+)\s+(\d+)\s+(\S+)\s+(\S+)"
    )

    row_re = re.compile(
        r"^\s*(\d+)\s+(\d+)\s+(.*?)\s*$"
    )

    # 開始セクタとセクタ数をキーにしてラベル情報を保持
    # MBRではパーティション番号、GPTなどではprovider名が
    # 表示される場合があるため、行の位置情報で対応付ける
    labels = {}

    if label_rc == 0:

        for line in label_output.splitlines():

            row = row_re.match(line)

            if not row:
                continue

            start = int(row.group(1))
            count = int(row.group(2))
            rest = row.group(3).strip()

            # 行末の容量表記を除去
            rest = re.sub(
                r"\s+\([^()]*\)\s*$",
                "",
                rest
            ).strip()

            if not rest or rest.startswith("- free -"):
                continue

            tokens = rest.split()

            if len(tokens) < 2:
                continue

            # 先頭はパーティション番号またはprovider名
            label = " ".join(tokens[1:])

            # [active] は属性として扱い、ラベルから除外
            label = label.replace("[active]", "").strip()

            labels[(start, count)] = label

    for line in output.splitlines():

        header = header_re.match(line)

        if header:

            total_sectors = int(header.group(2))
            scheme = header.group(4)

            continue

        row = row_re.match(line)

        if not row:
            continue

        start = int(row.group(1))
        count = int(row.group(2))
        rest = row.group(3).strip()

        # 行末の容量表記を除去
        rest = re.sub(
            r"\s+\([^()]*\)\s*$",
            "",
            rest
        ).strip()

        if not rest:
            continue

        # 未割り当て領域
        if rest.startswith("- free -"):

            parts.append({
                "start": start,
                "sectors": count,
                "provider": "",
                "label": "",
                "type": "-",
                "flags": "",
                "free": True,
                "filesystem": "-"
            })

            continue

        # provider名、パーティションタイプ、属性を取得
        tokens = rest.split()

        if len(tokens) < 2:
            continue

        provider = tokens[0]
        partition_type = tokens[1]
        flags_text = " ".join(tokens[2:])

        flags = ""

        if "[active]" in flags_text:
            flags = "active"

        # ラベルは開始セクタとセクタ数で対応付ける
        # (null) はgpartが返した値としてそのまま保持する
        label = labels.get((start, count), "")

        if "[active]" in label:
            flags = "active"
            label = label.replace("[active]", "").strip()

        parts.append({
            "start": start,
            "sectors": count,
            "provider": provider,
            "label": label,
            "type": partition_type,
            "flags": flags,
            "free": False,
            "filesystem": "判定中"
        })

    return scheme, total_sectors, parts, ""


def detect_filesystem(provider):
    """Helper経由でBitLockerを先に確認し、その後fstypで判定"""

    if not provider:
        return "-"

    # BitLockerのボリュームブートセクタを確認する。
    # オフセット3から8バイトが "-FVE-FS-" ならBitLockerと判定する。
    rc, output, error = privileged_command(
        ["bitlocker-read", provider],
        timeout=10,
        binary=True
    )

    if (
        rc == 0
        and len(output) >= 11
        and output[3:11] == b"-FVE-FS-"
    ):
        return "BitLocker"

    # BitLockerでなければ、従来どおりfstypで判定する。
    rc, output, error = privileged_command(
        ["fstyp", provider],
        timeout=10
    )

    if rc == 0 and output.strip():
        return output.strip().splitlines()[0]

    if "a password is required" in error.lower():
        return "sudo認証が必要"

    return "判定不可"


# --------------------------------------------------
# メイン画面
# --------------------------------------------------

class DiskManager:

    def __init__(self, root):

        self.root = root

        self.root.title("ディスク構成情報表示 - diskutility")
        self.root.geometry("1180x760")
        self.root.minsize(900, 620)
        self.root.configure(background=BG_COLOR)

        self.disks = []
        self.current_disk = None
        self.current_parts = []
        self.current_scheme = "-"

        self.smart_vars = {}
        self.geom_vars = {}

        self.setup_style()
        self.build_ui()
        self.refresh_disks()

    # ------------------------------
    # スタイル
    # ------------------------------

    def setup_style(self):

        style = ttk.Style()

        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(
            ".",
            font=FONT_NORMAL,
            background=BG_COLOR
        )

        style.configure(
            "TFrame",
            background=BG_COLOR
        )

        style.configure(
            "TLabel",
            font=FONT_NORMAL,
            background=BG_COLOR
        )

        # 情報パネルの項目名と実データでフォントを分ける
        style.configure(
            "InfoHeading.TLabel",
            font=FONT_HEADING,
            background=BG_COLOR
        )

        style.configure(
            "InfoValue.TLabel",
            font=FONT_NORMAL,
            background=BG_COLOR
        )

        style.configure(
            "TButton",
            font=FONT_BUTTON,
            padding=(10, 5),
            background=BG_COLOR
        )

        style.configure(
            "TLabelframe",
            background=BG_COLOR
        )

        style.configure(
            "TLabelframe.Label",
            font=FONT_HEADING,
            background=BG_COLOR
        )

        style.configure(
            "Treeview",
            font=FONT_NORMAL,
            rowheight=28,
            background="#FFFFFF",
            fieldbackground="#FFFFFF"
        )

        style.configure(
            "Treeview.Heading",
            font=FONT_HEADING,
            background=BG_COLOR
        )

    # ------------------------------
    # 情報パネル作成
    # ------------------------------

    def create_info_panel(self, parent, title, fields):

        panel = ttk.LabelFrame(
            parent,
            text=title,
            padding=8
        )

        variables = {}

        for row, (label, key) in enumerate(fields):

            ttk.Label(
                panel,
                text=f"{label}：",
                style="InfoHeading.TLabel"
            ).grid(
                row=row,
                column=0,
                sticky="nw",
                padx=(0, 6),
                pady=3
            )

            var = tk.StringVar(value="-")

            ttk.Label(
                panel,
                textvariable=var,
                wraplength=330,
                justify="left",
                style="InfoValue.TLabel"
            ).grid(
                row=row,
                column=1,
                sticky="ew",
                pady=3
            )

            variables[key] = var

        panel.columnconfigure(1, weight=1)

        return panel, variables

    # ------------------------------
    # 画面構築
    # ------------------------------

    def build_ui(self):

        outer = ttk.Frame(
            self.root,
            padding=12
        )

        outer.pack(
            fill="both",
            expand=True
        )

        # 左右分割
        main = ttk.Panedwindow(
            outer,
            orient="horizontal"
        )

        main.pack(
            fill="both",
            expand=True
        )

        left = ttk.LabelFrame(
            main,
            text="接続ディスク",
            padding=8
        )

        right = ttk.Frame(main)

        main.add(left, weight=1)
        main.add(right, weight=4)

        # ディスク一覧
        self.disk_list = tk.Listbox(
            left,
            font=FONT_NORMAL,
            activestyle="dotbox",
            selectbackground="#356A91",
            selectforeground="white",
            exportselection=False,
            background="#FFFFFF",
            highlightbackground=BG_COLOR,
            relief="flat"
        )

        self.disk_list.pack(
            fill="both",
            expand=True
        )

        self.disk_list.bind(
            "<<ListboxSelect>>",
            self.on_select_disk
        )

        # 再読み込みボタン
        ttk.Button(
            left,
            text="再読み込み",
            command=self.refresh_disks
        ).pack(
            fill="x",
            pady=(8, 0)
        )

        # ディスク情報パネル
        info_area = ttk.Frame(right)

        info_area.pack(
            fill="x",
            pady=(0, 10)
        )

        info_area.columnconfigure(0, weight=1)
        info_area.columnconfigure(1, weight=1)

        # smartctl版
        smart_fields = [
            ("デバイス", "device"),
            ("モデル", "model"),
            ("シリアル番号", "serial"),
            ("容量", "capacity"),
            ("セクタサイズ", "sector_sizes"),
            ("回転数", "rotation_rate"),
            ("フォームファクタ", "form_factor"),
            ("接続規格", "interface_version"),
        ]

        smart_panel, self.smart_vars = self.create_info_panel(
            info_area,
            "ディスク情報 smartctl版",
            smart_fields
        )

        smart_panel.grid(
            row=0,
            column=0,
            sticky="nsew",
            padx=(0, 5)
        )

        # geom版
        # smartctl版と同じ並び順にし、対応する項目を同じ高さに配置
        geom_fields = [
            ("デバイス名", "name"),
            ("説明", "descr"),
            ("識別", "ident"),
            ("メディアサイズ", "mediasize"),
            ("セクタサイズ", "sectorsize"),
            ("ストライプサイズ", "stripesize"),
            ("回転数", "rotationrate"),
        ]

        geom_panel, self.geom_vars = self.create_info_panel(
            info_area,
            "ディスク情報 geom版",
            geom_fields
        )

        geom_panel.grid(
            row=0,
            column=1,
            sticky="nsew",
            padx=(5, 0)
        )

        # パーティション図
        self.layout_frame = ttk.LabelFrame(
            right,
            text="パーティション構成（-）",
            padding=10
        )

        self.layout_frame.pack(
            fill="x",
            pady=(0, 10)
        )

        self.layout_canvas = tk.Canvas(
            self.layout_frame,
            height=90,
            background=BG_COLOR,
            highlightthickness=1,
            highlightbackground="#C7CDD4"
        )

        self.layout_canvas.pack(
            fill="x",
            expand=True
        )

        self.layout_canvas.bind(
            "<Configure>",
            lambda event: self.draw_layout()
        )

        # 領域一覧
        table_frame = ttk.LabelFrame(
            right,
            text="領域の詳細",
            padding=8
        )

        table_frame.pack(
            fill="both",
            expand=True
        )

        columns = (
            "provider",
            "label",
            "type",
            "filesystem",
            "start",
            "size",
            "flags"
        )

        self.tree = ttk.Treeview(
            table_frame,
            columns=columns,
            show="headings"
        )

        headings = {
            "provider": "デバイス名",
            "label": "ラベル",
            "type": "タイプ",
            "filesystem": "ファイルシステム",
            "start": "開始セクタ",
            "size": "容量",
            "flags": "属性"
        }

        widths = {
            "provider": 125,
            "label": 130,
            "type": 145,
            "filesystem": 150,
            "start": 110,
            "size": 120,
            "flags": 80
        }

        for key in columns:

            self.tree.heading(
                key,
                text=headings[key]
            )

            # 数値項目は右揃え
            if key in ("start", "size"):
                anchor = "e"
            else:
                anchor = "center"

            self.tree.column(
                key,
                width=widths[key],
                minwidth=75,
                anchor=anchor
            )

        yscroll = ttk.Scrollbar(
            table_frame,
            orient="vertical",
            command=self.tree.yview
        )

        xscroll = ttk.Scrollbar(
            table_frame,
            orient="horizontal",
            command=self.tree.xview
        )

        self.tree.configure(
            yscrollcommand=yscroll.set,
            xscrollcommand=xscroll.set
        )

        self.tree.grid(
            row=0,
            column=0,
            sticky="nsew"
        )

        yscroll.grid(
            row=0,
            column=1,
            sticky="ns"
        )

        xscroll.grid(
            row=1,
            column=0,
            sticky="ew"
        )

        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)

        # ステータス
        self.status_var = tk.StringVar(
            value="起動しました"
        )

        ttk.Label(
            outer,
            textvariable=self.status_var,
            anchor="w"
        ).pack(
            fill="x",
            pady=(8, 0)
        )

    # ------------------------------
    # ディスク一覧更新
    # ------------------------------

    def refresh_disks(self):

        selected_name = (
            self.current_disk["name"]
            if self.current_disk else None
        )

        try:
            self.disks = get_disks()

        except RuntimeError as exc:

            messagebox.showerror(
                "読み込みエラー",
                str(exc)
            )

            return

        self.disk_list.delete(0, "end")

        for disk in self.disks:

            label = (
                f'{disk["name"]}  '
                f'({human_size(disk["bytes"])})'
            )

            self.disk_list.insert(
                "end",
                label
            )

        if not self.disks:

            self.clear_details()

            self.status_var.set(
                "ディスクが見つかりません"
            )

            return

        index = next(
            (
                i for i, disk in enumerate(self.disks)
                if disk["name"] == selected_name
            ),
            0
        )

        self.disk_list.selection_set(index)
        self.disk_list.activate(index)

        self.show_disk(self.disks[index])

    def on_select_disk(self, event=None):

        selection = self.disk_list.curselection()

        if selection:

            self.show_disk(
                self.disks[selection[0]]
            )

    # ------------------------------
    # ディスク詳細表示
    # ------------------------------

    def show_disk(self, disk):

        self.current_disk = disk

        # smartctl版情報
        smart = get_smart_info(
            disk["name"],
            disk["ident"],
            disk["descr"]
        )

        smart_values = {
            "device": f'/dev/{disk["name"]}',
            "model": smart["model"],
            "serial": smart["serial"],
            "capacity": smart["capacity"],
            "sector_sizes": smart["sector_sizes"],
            "rotation_rate": smart["rotation_rate"],
            "form_factor": smart["form_factor"],
            "interface_version": smart["interface_version"],
        }

        for key, value in smart_values.items():
            self.smart_vars[key].set(value)

        # geom版情報
        geom_values = {
            "name": disk["name"],
            "mediasize": (
                human_size(disk["bytes"])
                if disk["bytes"] else "-"
            ),
            "sectorsize": disk["sectorsize"],
            "stripesize": disk["stripesize"],
            "descr": disk["descr"],
            "ident": disk["ident"],
            "rotationrate": disk["rotationrate"],
        }

        for key, value in geom_values.items():
            self.geom_vars[key].set(value)

        # パーティション情報
        scheme, total, parts, error = get_partitions(
            disk["name"]
        )

        if error:

            self.current_scheme = "-"

            self.layout_frame.configure(
                text="パーティション構成（-）"
            )

            self.current_parts = []

            self.populate_table()
            self.draw_layout()

            self.status_var.set(error)

            return

        self.current_scheme = scheme

        self.layout_frame.configure(
            text=f"パーティション構成（{scheme}）"
        )

        self.current_parts = parts

        # ファイルシステム判定
        for part in self.current_parts:

            if not part["free"]:

                part["filesystem"] = detect_filesystem(
                    part["provider"]
                )

        self.populate_table()
        self.draw_layout()

        self.status_var.set(
            f'{disk["name"]} の情報を表示中'
        )

    # ------------------------------
    # 一覧表
    # ------------------------------

    def populate_table(self):

        for item in self.tree.get_children():
            self.tree.delete(item)

        if not self.current_disk:
            return

        sector = 512

        try:
            sector = int(
                self.current_disk["sectorsize"]
            )
        except (ValueError, TypeError):
            pass

        for part in self.current_parts:

            provider = part["provider"] or "-"
            label = part["label"] or "-"

            size = part["sectors"] * sector

            self.tree.insert(
                "",
                "end",
                values=(
                    provider,
                    label,
                    part["type"],
                    part["filesystem"],
                    f'{part["start"]:,}',
                    human_size(size),
                    part["flags"] or "-"
                )
            )

    # ------------------------------
    # パーティション図
    # ------------------------------

    def segment_color(self, part):

        if part["free"]:
            return COLORS["free"]

        text = (
            part["label"] + " "
            + part["type"] + " "
            + part["filesystem"]
        ).lower()

        if "swap" in text:
            return COLORS["swap"]

        if "zfs" in text:
            return COLORS["zfs"]

        if "efi" in text or "boot" in text:
            return COLORS["efi"]

        if "ufs" in text:
            return COLORS["ufs"]

        return COLORS["other"]

    def draw_layout(self):

        canvas = self.layout_canvas
        canvas.delete("all")

        if not self.current_disk or not self.current_parts:

            canvas.create_text(
                15, 45,
                anchor="w",
                text="パーティション情報がありません",
                font=FONT_NORMAL,
                fill="#555555"
            )

            return

        canvas.update_idletasks()

        width = max(canvas.winfo_width(), 300)

        left = 12
        right = width - 12

        usable = right - left

        bar_top = 18
        bar_bottom = 72

        total = sum(
            part["sectors"]
            for part in self.current_parts
        )

        if total <= 0:
            return

        # セクタ数に応じて幅を計算
        raw_widths = [
            usable * part["sectors"] / total
            for part in self.current_parts
        ]

        # 小さすぎる領域には最小幅を確保
        min_width = 5

        small = [
            i for i, value in enumerate(raw_widths)
            if value < min_width
        ]

        large = [
            i for i, value in enumerate(raw_widths)
            if value >= min_width
        ]

        # 最小幅の確保が画面幅を超えないよう調整
        if len(small) * min_width >= usable:

            scale = usable / max(1, len(small))

            widths = [
                scale if i in small else 0
                for i in range(len(raw_widths))
            ]

        else:

            widths = [0.0] * len(raw_widths)

            reserved = len(small) * min_width
            remaining = usable - reserved

            large_total = sum(
                raw_widths[i] for i in large
            )

            for i in small:
                widths[i] = min_width

            for i in large:

                widths[i] = (
                    remaining * raw_widths[i] / large_total
                    if large_total else 0
                )

        # 誤差を最後の領域で補正
        if widths:
            widths[-1] += usable - sum(widths)

        x = left

        for part, segment_width in zip(
            self.current_parts,
            widths
        ):

            x2 = x + segment_width

            color = self.segment_color(part)

            canvas.create_rectangle(
                x,
                bar_top,
                x2,
                bar_bottom,
                fill=color,
                outline="#FFFFFF",
                width=1
            )

            # 十分な幅がある領域は名前を表示
            if segment_width >= 110 and not part["free"]:

                label = part["provider"]

                fs = part["filesystem"]

                if fs not in (
                    "判定中",
                    "判定不可",
                    "sudo認証が必要",
                    "-"
                ):
                    label += "\n" + fs

                canvas.create_text(
                    (x + x2) / 2,
                    (bar_top + bar_bottom) / 2,
                    text=label,
                    font=FONT_NORMAL,
                    fill="#FFFFFF",
                    justify="center"
                )

            x = x2

    # ------------------------------
    # 初期化
    # ------------------------------

    def clear_details(self):

        self.current_disk = None
        self.current_parts = []
        self.current_scheme = "-"

        for var in self.smart_vars.values():
            var.set("-")

        for var in self.geom_vars.values():
            var.set("-")

        self.layout_frame.configure(
            text="パーティション構成（-）"
        )

        self.populate_table()
        self.draw_layout()


def main():

    root = tk.Tk()

    app = DiskManager(root)

    root.mainloop()


if __name__ == "__main__":
    main()
