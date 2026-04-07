"""
AudioDeviceSwitcher - Windows Default Audio Device Switcher
ボタン一つでWindowsのデフォルトオーディオデバイスを切り替えるアプリケーション
"""

import json
import os
import sys
import ctypes
from pathlib import Path

import comtypes
from comtypes import COMMETHOD, HRESULT, POINTER, GUID
import customtkinter as ctk
import keyboard

# ============================================================
# Windows Core Audio API - COM Interfaces
# ============================================================

# GUIDs
CLSID_MMDeviceEnumerator = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
IID_IMMDeviceEnumerator = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
IID_IPolicyConfig = GUID("{F8679F50-850A-41CF-9C72-430F290290C8}")
CLSID_PolicyConfigClient = GUID("{870AF99C-171D-4F9E-AF0D-E63DF40C2BC9}")

# EDataFlow
eRender = 0  # Output devices
eCapture = 1  # Input devices
eAll = 2

# ERole
eConsole = 0
eMultimedia = 1
eCommunications = 2

# DEVICE_STATE
DEVICE_STATE_ACTIVE = 0x00000001

# Property keys
PKEY_Device_FriendlyName = (GUID("{A45C254E-DF1C-4EFD-8020-67D146A850E0}"), 14)
PKEY_DeviceInterface_FriendlyName = (GUID("{026E516E-B814-414B-8384-342101764A98}"), 2)


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [
        ("fmtid", GUID),
        ("pid", ctypes.c_ulong),
    ]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("wReserved1", ctypes.c_ushort),
        ("wReserved2", ctypes.c_ushort),
        ("wReserved3", ctypes.c_ushort),
        ("pwszVal", ctypes.c_wchar_p),
        ("reserved", ctypes.c_ulonglong),
    ]


class IPropertyStore(comtypes.IUnknown):
    _iid_ = GUID("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(ctypes.c_ulong), "cProps")),
        COMMETHOD([], HRESULT, "GetAt", (["in"], ctypes.c_ulong, "iProp"), (["out"], POINTER(PROPERTYKEY), "pkey")),
        COMMETHOD(
            [],
            HRESULT,
            "GetValue",
            (["in"], POINTER(PROPERTYKEY), "key"),
            (["out"], POINTER(PROPVARIANT), "pv"),
        ),
    ]


class IMMDevice(comtypes.IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [
        COMMETHOD(
            [],
            HRESULT,
            "Activate",
            (["in"], POINTER(GUID), "iid"),
            (["in"], ctypes.c_ulong, "dwClsCtx"),
            (["in"], POINTER(PROPVARIANT), "pActivationParams"),
            (["out"], POINTER(ctypes.c_void_p), "ppInterface"),
        ),
        COMMETHOD(
            [],
            HRESULT,
            "OpenPropertyStore",
            (["in"], ctypes.c_ulong, "stgmAccess"),
            (["out"], POINTER(POINTER(IPropertyStore)), "ppProperties"),
        ),
        COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(ctypes.c_wchar_p), "ppstrId")),
        COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(ctypes.c_ulong), "pdwState")),
    ]


class IMMDeviceCollection(comtypes.IUnknown):
    _iid_ = GUID("{0BD7A1BE-7A1A-44DB-8397-CC5392387B5E}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(ctypes.c_ulong), "pcDevices")),
        COMMETHOD(
            [],
            HRESULT,
            "Item",
            (["in"], ctypes.c_ulong, "nDevice"),
            (["out"], POINTER(POINTER(IMMDevice)), "ppDevice"),
        ),
    ]


class IMMDeviceEnumerator(comtypes.IUnknown):
    _iid_ = IID_IMMDeviceEnumerator
    _methods_ = [
        COMMETHOD(
            [],
            HRESULT,
            "EnumAudioEndpoints",
            (["in"], ctypes.c_ulong, "dataFlow"),
            (["in"], ctypes.c_ulong, "dwStateMask"),
            (["out"], POINTER(POINTER(IMMDeviceCollection)), "ppDevices"),
        ),
        COMMETHOD(
            [],
            HRESULT,
            "GetDefaultAudioEndpoint",
            (["in"], ctypes.c_ulong, "dataFlow"),
            (["in"], ctypes.c_ulong, "role"),
            (["out"], POINTER(POINTER(IMMDevice)), "ppEndpoint"),
        ),
    ]


class IPolicyConfig(comtypes.IUnknown):
    _iid_ = IID_IPolicyConfig
    _methods_ = [
        COMMETHOD([], HRESULT, "Reserved1"),
        COMMETHOD([], HRESULT, "Reserved2"),
        COMMETHOD([], HRESULT, "Reserved3"),
        COMMETHOD([], HRESULT, "Reserved4"),
        COMMETHOD([], HRESULT, "Reserved5"),
        COMMETHOD([], HRESULT, "Reserved6"),
        COMMETHOD([], HRESULT, "Reserved7"),
        COMMETHOD([], HRESULT, "Reserved8"),
        COMMETHOD([], HRESULT, "Reserved9"),
        COMMETHOD([], HRESULT, "Reserved10"),
        COMMETHOD(
            [],
            HRESULT,
            "SetDefaultEndpoint",
            (["in"], ctypes.c_wchar_p, "wszDeviceId"),
            (["in"], ctypes.c_ulong, "eRole"),
        ),
    ]


# ============================================================
# Audio Device Manager
# ============================================================


class AudioDeviceManager:
    """Windowsオーディオデバイスの列挙と切り替えを管理するクラス"""

    def __init__(self):
        comtypes.CoInitialize()
        self._enumerator = comtypes.CoCreateInstance(
            CLSID_MMDeviceEnumerator,
            IMMDeviceEnumerator,
            comtypes.CLSCTX_ALL,
        )

    def get_all_output_devices(self):
        """すべてのアクティブな出力デバイスを取得"""
        devices = []
        try:
            collection = self._enumerator.EnumAudioEndpoints(eRender, DEVICE_STATE_ACTIVE)
            count = collection.GetCount()
            for i in range(count):
                device = collection.Item(i)
                device_id = device.GetId()
                prop_store = device.OpenPropertyStore(0)  # STGM_READ

                # Friendly name
                key = PROPERTYKEY()
                key.fmtid = PKEY_Device_FriendlyName[0]
                key.pid = PKEY_Device_FriendlyName[1]
                pv = prop_store.GetValue(key)
                friendly_name = pv.pwszVal or "Unknown Device"

                devices.append({
                    "id": device_id,
                    "name": friendly_name,
                })
        except Exception as e:
            print(f"Error enumerating devices: {e}")
        return devices

    def get_default_device_id(self):
        """現在のデフォルト出力デバイスのIDを取得"""
        try:
            default_device = self._enumerator.GetDefaultAudioEndpoint(eRender, eConsole)
            return default_device.GetId()
        except Exception:
            return None

    def set_default_device(self, device_id):
        """デフォルト出力デバイスを設定"""
        try:
            policy_config = comtypes.CoCreateInstance(
                CLSID_PolicyConfigClient,
                IPolicyConfig,
                comtypes.CLSCTX_ALL,
            )
            # Set for all roles
            policy_config.SetDefaultEndpoint(device_id, eConsole)
            policy_config.SetDefaultEndpoint(device_id, eMultimedia)
            policy_config.SetDefaultEndpoint(device_id, eCommunications)
            return True
        except Exception as e:
            print(f"Error setting default device: {e}")
            return False


# ============================================================
# Configuration Manager
# ============================================================

# PyInstaller --onefile の場合、__file__は一時フォルダを指すため
# exeの実際の場所を基準にする
if getattr(sys, 'frozen', False):
    # PyInstallerでビルドされた場合 → exeと同じフォルダ
    _APP_DIR = Path(sys.executable).parent
else:
    # 通常のPython実行 → スクリプトと同じフォルダ
    _APP_DIR = Path(__file__).parent

CONFIG_FILE = _APP_DIR / "audiodeviceswitcher_config.json"


def load_config():
    """設定ファイルを読み込む"""
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"slots": []}


def save_config(config):
    """設定ファイルに保存する"""
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


# ============================================================
# Color Palette & Styling Constants
# ============================================================

COLORS = {
    "bg_dark": "#0F0F1A",
    "bg_card": "#1A1A2E",
    "bg_card_hover": "#22223A",
    "accent_blue": "#4361EE",
    "accent_purple": "#7B2FF7",
    "accent_cyan": "#00D4FF",
    "accent_green": "#00E676",
    "accent_red": "#FF3D71",
    "accent_orange": "#FF9F43",
    "text_primary": "#EAEAEA",
    "text_secondary": "#8888AA",
    "text_muted": "#555570",
    "border": "#2A2A45",
    "active_glow": "#4361EE",
    "success": "#00E676",
    "warning": "#FF9F43",
}

SLOT_COLORS = [
    ("#4361EE", "#3A56D4"),  # Blue
    ("#7B2FF7", "#6A28D6"),  # Purple
    ("#00D4FF", "#00B8DB"),  # Cyan
    ("#FF9F43", "#E08A38"),  # Orange
    ("#00E676", "#00C964"),  # Green
    ("#FF3D71", "#E03563"),  # Red
    ("#F72585", "#D62073"),  # Pink
    ("#4CC9F0", "#42ADD0"),  # Light Blue
]


# ============================================================
# GUI Application
# ============================================================


class DeviceSlotButton(ctk.CTkFrame):
    """個別のデバイススロットボタン"""

    def __init__(self, master, slot_index, device_info=None, color_pair=None,
                 on_click=None, on_assign=None, on_remove=None, is_active=False):
        super().__init__(master, corner_radius=16, fg_color=COLORS["bg_card"],
                         border_width=2, border_color=COLORS["border"])

        self.slot_index = slot_index
        self.device_info = device_info
        self.on_click = on_click
        self.on_assign = on_assign
        self.on_remove = on_remove
        self.color_pair = color_pair or SLOT_COLORS[slot_index % len(SLOT_COLORS)]
        self.is_active = is_active

        self._build_ui()
        self._update_active_state()

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)

        # Top indicator bar
        accent_color = self.color_pair[0]
        self.indicator = ctk.CTkFrame(self, height=4, corner_radius=2,
                                       fg_color=accent_color if self.device_info else COLORS["text_muted"])
        self.indicator.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 0))

        # Slot number
        self.slot_label = ctk.CTkLabel(
            self, text=f"SLOT {self.slot_index + 1}",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=self.color_pair[0] if self.device_info else COLORS["text_muted"],
        )
        self.slot_label.grid(row=1, column=0, sticky="w", padx=20, pady=(8, 0))

        if self.device_info:
            # Device name
            self.device_label = ctk.CTkLabel(
                self,
                text=self.device_info["name"],
                font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
                text_color=COLORS["text_primary"],
                wraplength=260, justify="left",
            )
            self.device_label.grid(row=2, column=0, sticky="w", padx=20, pady=(4, 2))

            # Status label
            self.status_label = ctk.CTkLabel(
                self, text="",
                font=ctk.CTkFont(family="Segoe UI", size=11),
                text_color=COLORS["text_secondary"],
            )
            self.status_label.grid(row=3, column=0, sticky="w", padx=20, pady=(0, 4))

            # Button row
            btn_frame = ctk.CTkFrame(self, fg_color="transparent")
            btn_frame.grid(row=4, column=0, sticky="ew", padx=16, pady=(4, 14))
            btn_frame.grid_columnconfigure(0, weight=1)
            btn_frame.grid_columnconfigure(1, weight=0)

            self.switch_btn = ctk.CTkButton(
                btn_frame, text="🔊  切り替え", height=38, corner_radius=10,
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                fg_color=self.color_pair[0], hover_color=self.color_pair[1],
                command=self._on_switch_click,
            )
            self.switch_btn.grid(row=0, column=0, sticky="ew", padx=(0, 6))

            self.remove_btn = ctk.CTkButton(
                btn_frame, text="✕", width=38, height=38, corner_radius=10,
                font=ctk.CTkFont(size=14, weight="bold"),
                fg_color=COLORS["bg_card_hover"], hover_color=COLORS["accent_red"],
                text_color=COLORS["text_secondary"],
                command=self._on_remove_click,
            )
            self.remove_btn.grid(row=0, column=1, sticky="e")

        else:
            # Empty slot - show add button
            self.add_btn = ctk.CTkButton(
                self, text="＋  デバイスを追加",
                height=50, corner_radius=12,
                font=ctk.CTkFont(family="Segoe UI", size=13),
                fg_color="transparent", hover_color=COLORS["bg_card_hover"],
                text_color=COLORS["text_muted"],
                border_width=2, border_color=COLORS["border"],
                command=self._on_assign_click,
            )
            self.add_btn.grid(row=2, column=0, sticky="ew", padx=20, pady=(8, 14))

            # Spacer
            spacer = ctk.CTkLabel(self, text="", height=10)
            spacer.grid(row=3, column=0)

    def _on_switch_click(self):
        if self.on_click and self.device_info:
            self.on_click(self.slot_index, self.device_info)

    def _on_assign_click(self):
        if self.on_assign:
            self.on_assign(self.slot_index)

    def _on_remove_click(self):
        if self.on_remove:
            self.on_remove(self.slot_index)

    def _update_active_state(self):
        if self.is_active and self.device_info:
            self.configure(border_color=self.color_pair[0])
            if hasattr(self, "status_label"):
                self.status_label.configure(text="● 現在のデバイス", text_color=COLORS["success"])
            if hasattr(self, "switch_btn"):
                self.switch_btn.configure(text="✓  使用中", state="disabled",
                                           fg_color=COLORS["text_muted"])
        else:
            self.configure(border_color=COLORS["border"])
            if hasattr(self, "status_label"):
                self.status_label.configure(text="クリックで切り替え", text_color=COLORS["text_secondary"])

    def set_active(self, active):
        self.is_active = active
        self._update_active_state()


class DevicePickerDialog(ctk.CTkToplevel):
    """デバイス選択ダイアログ"""

    def __init__(self, master, devices, existing_ids=None):
        super().__init__(master)
        self.title("デバイスを選択")
        self.geometry("500x450")
        self.resizable(False, False)
        self.configure(fg_color=COLORS["bg_dark"])
        self.selected_device = None
        self.existing_ids = existing_ids or []

        # Center on parent
        self.transient(master)
        self.grab_set()

        self._build_ui(devices)
        self.after(100, self._center_window)

    def _center_window(self):
        self.update_idletasks()
        parent = self.master
        px = parent.winfo_rootx() + parent.winfo_width() // 2
        py = parent.winfo_rooty() + parent.winfo_height() // 2
        w = self.winfo_width()
        h = self.winfo_height()
        self.geometry(f"+{px - w // 2}+{py - h // 2}")

    def _build_ui(self, devices):
        # Header
        header = ctk.CTkLabel(
            self, text="🎧  オーディオデバイスを選択",
            font=ctk.CTkFont(family="Segoe UI", size=18, weight="bold"),
            text_color=COLORS["text_primary"],
        )
        header.pack(padx=24, pady=(24, 4))

        sub = ctk.CTkLabel(
            self, text="スロットに追加するデバイスを選んでください",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=COLORS["text_secondary"],
        )
        sub.pack(padx=24, pady=(0, 16))

        # Scrollable list
        scroll_frame = ctk.CTkScrollableFrame(
            self, fg_color=COLORS["bg_card"], corner_radius=12,
            border_width=1, border_color=COLORS["border"],
        )
        scroll_frame.pack(fill="both", expand=True, padx=24, pady=(0, 16))

        if not devices:
            no_dev = ctk.CTkLabel(
                scroll_frame, text="デバイスが見つかりません",
                font=ctk.CTkFont(size=13), text_color=COLORS["text_muted"],
            )
            no_dev.pack(pady=40)
        else:
            for dev in devices:
                already_assigned = dev["id"] in self.existing_ids
                self._add_device_row(scroll_frame, dev, already_assigned)

        # Cancel button
        cancel_btn = ctk.CTkButton(
            self, text="キャンセル", height=40, corner_radius=10,
            font=ctk.CTkFont(family="Segoe UI", size=13),
            fg_color=COLORS["bg_card"], hover_color=COLORS["bg_card_hover"],
            text_color=COLORS["text_secondary"],
            command=self.destroy,
        )
        cancel_btn.pack(padx=24, pady=(0, 20))

    def _add_device_row(self, parent, device, already_assigned):
        row = ctk.CTkFrame(parent, fg_color="transparent", corner_radius=10)
        row.pack(fill="x", padx=8, pady=4)
        row.grid_columnconfigure(0, weight=1)

        name_label = ctk.CTkLabel(
            row, text=device["name"],
            font=ctk.CTkFont(family="Segoe UI", size=13),
            text_color=COLORS["text_primary"] if not already_assigned else COLORS["text_muted"],
            anchor="w",
        )
        name_label.grid(row=0, column=0, sticky="w", padx=8, pady=8)

        if already_assigned:
            tag = ctk.CTkLabel(
                row, text="追加済み",
                font=ctk.CTkFont(size=11),
                text_color=COLORS["text_muted"],
            )
            tag.grid(row=0, column=1, padx=8)
        else:
            select_btn = ctk.CTkButton(
                row, text="追加", width=70, height=32, corner_radius=8,
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                fg_color=COLORS["accent_blue"], hover_color=COLORS["accent_purple"],
                command=lambda d=device: self._select(d),
            )
            select_btn.grid(row=0, column=1, padx=8)

    def _select(self, device):
        self.selected_device = device
        self.destroy()


class AudioSwitcherApp(ctk.CTk):
    """メインアプリケーション"""

    MAX_SLOTS = 8

    def __init__(self):
        super().__init__()

        # App setup
        self.title("AudioDeviceSwitcher")
        self.geometry("720x680")
        self.minsize(600, 500)
        self.configure(fg_color=COLORS["bg_dark"])

        # Set icon (if we had one)
        self.iconbitmap(default="") if False else None

        # Audio manager
        self.audio_mgr = AudioDeviceManager()

        # Load config
        self.config = load_config()

        # Build UI
        self._build_ui()

        # Initial refresh
        self._refresh_slots()

        # Poll for device changes every 3 seconds
        self._poll_default_device()

        # Arrow key navigation (local - when app is focused)
        self.bind("<Right>", self._on_arrow_right)
        self.bind("<Left>", self._on_arrow_left)

        # Global hotkeys (Ctrl+Alt+Arrow - works even when app is not focused)
        self._register_global_hotkeys()

        # Cleanup on close
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self):
        # ---- Header ----
        header_frame = ctk.CTkFrame(self, fg_color="transparent")
        header_frame.pack(fill="x", padx=32, pady=(28, 0))
        header_frame.grid_columnconfigure(1, weight=1)

        title = ctk.CTkLabel(
            header_frame, text="🔊  AudioDeviceSwitcher",
            font=ctk.CTkFont(family="Segoe UI", size=26, weight="bold"),
            text_color=COLORS["text_primary"],
        )
        title.grid(row=0, column=0, sticky="w")

        self.current_device_label = ctk.CTkLabel(
            header_frame, text="",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=COLORS["text_secondary"],
        )
        self.current_device_label.grid(row=1, column=0, sticky="w", pady=(2, 0))

        # Refresh button
        refresh_btn = ctk.CTkButton(
            header_frame, text="🔄  更新", width=90, height=36, corner_radius=10,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            fg_color=COLORS["bg_card"], hover_color=COLORS["bg_card_hover"],
            text_color=COLORS["text_secondary"],
            command=self._refresh_slots,
        )
        refresh_btn.grid(row=0, column=2, rowspan=2, sticky="e", padx=(8, 0))

        # Separator
        sep = ctk.CTkFrame(self, height=1, fg_color=COLORS["border"])
        sep.pack(fill="x", padx=32, pady=(16, 0))

        # ---- Scrollable Slot Area ----
        self.slot_container = ctk.CTkScrollableFrame(
            self, fg_color="transparent",
            scrollbar_button_color=COLORS["bg_card"],
            scrollbar_button_hover_color=COLORS["bg_card_hover"],
        )
        self.slot_container.pack(fill="both", expand=True, padx=24, pady=(16, 8))
        self.slot_container.grid_columnconfigure(0, weight=1)
        self.slot_container.grid_columnconfigure(1, weight=1)

        # ---- Footer ----
        footer = ctk.CTkFrame(self, fg_color="transparent", height=50)
        footer.pack(fill="x", padx=32, pady=(0, 20))
        footer.grid_columnconfigure(0, weight=1)

        add_slot_btn = ctk.CTkButton(
            footer, text="＋  スロットを追加", height=42, corner_radius=12,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            fg_color=COLORS["accent_blue"], hover_color=COLORS["accent_purple"],
            command=self._add_new_slot,
        )
        add_slot_btn.grid(row=0, column=0, sticky="ew")

        self.status_bar = ctk.CTkLabel(
            footer, text="",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=COLORS["text_muted"],
        )
        self.status_bar.grid(row=1, column=0, pady=(6, 0))

    def _refresh_slots(self):
        """スロットUIを再構築"""
        # Get current default device
        current_id = self.audio_mgr.get_default_device_id()

        # Update header
        if current_id:
            all_devs = self.audio_mgr.get_all_output_devices()
            current_name = next((d["name"] for d in all_devs if d["id"] == current_id), "不明")
            self.current_device_label.configure(text=f"現在: {current_name}")

        # Clear existing slots
        for widget in self.slot_container.winfo_children():
            widget.destroy()

        slots = self.config.get("slots", [])

        # Ensure at least one empty slot exists for adding
        if len(slots) == 0:
            slots.append(None)
            self.config["slots"] = slots

        for i, slot_data in enumerate(slots):
            is_active = False
            if slot_data and current_id:
                is_active = slot_data.get("id") == current_id

            col = i % 2
            row = i // 2

            slot_btn = DeviceSlotButton(
                self.slot_container,
                slot_index=i,
                device_info=slot_data,
                color_pair=SLOT_COLORS[i % len(SLOT_COLORS)],
                on_click=self._on_slot_click,
                on_assign=self._on_slot_assign,
                on_remove=self._on_slot_remove,
                is_active=is_active,
            )
            slot_btn.grid(row=row, column=col, sticky="nsew", padx=8, pady=8)

        # Configure column weights
        self.slot_container.grid_columnconfigure(0, weight=1)
        self.slot_container.grid_columnconfigure(1, weight=1)

    def _on_slot_click(self, slot_index, device_info):
        """スロットボタンクリック → デバイス切り替え"""
        device_id = device_info["id"]
        device_name = device_info["name"]

        self._show_status(f"⏳  {device_name} に切り替え中...")
        self.update()

        success = self.audio_mgr.set_default_device(device_id)
        if success:
            self._show_status(f"✅  {device_name} に切り替えました！")
        else:
            self._show_status(f"❌  切り替えに失敗しました")

        # Refresh UI
        self.after(300, self._refresh_slots)

    def _on_slot_assign(self, slot_index):
        """スロットにデバイスを割り当て"""
        all_devices = self.audio_mgr.get_all_output_devices()

        # Gather already assigned IDs
        existing_ids = []
        for s in self.config.get("slots", []):
            if s:
                existing_ids.append(s["id"])

        dialog = DevicePickerDialog(self, all_devices, existing_ids)
        self.wait_window(dialog)

        if dialog.selected_device:
            slots = self.config.get("slots", [])
            while len(slots) <= slot_index:
                slots.append(None)
            slots[slot_index] = dialog.selected_device
            self.config["slots"] = slots
            save_config(self.config)
            self._show_status(f"✅  スロット {slot_index + 1} に {dialog.selected_device['name']} を追加しました")
            self._refresh_slots()

    def _on_slot_remove(self, slot_index):
        """スロットからデバイスを削除"""
        slots = self.config.get("slots", [])
        if slot_index < len(slots):
            removed_name = slots[slot_index]["name"] if slots[slot_index] else ""
            slots.pop(slot_index)
            self.config["slots"] = slots
            save_config(self.config)
            self._show_status(f"🗑  {removed_name} をスロットから削除しました")
            self._refresh_slots()

    def _add_new_slot(self):
        """新しい空スロットを追加してデバイスを選択"""
        slots = self.config.get("slots", [])
        if len(slots) >= self.MAX_SLOTS:
            self._show_status(f"⚠  最大 {self.MAX_SLOTS} スロットまでです")
            return
        new_index = len(slots)
        self._on_slot_assign(new_index)

    def _show_status(self, text):
        """ステータスバーにメッセージを表示"""
        self.status_bar.configure(text=text)
        # Auto-clear after 4 seconds
        self.after(4000, lambda: self.status_bar.configure(text=""))

    def _poll_default_device(self):
        """デフォルトデバイスの変更を定期的にチェック"""
        try:
            current_id = self.audio_mgr.get_default_device_id()
            if current_id:
                all_devs = self.audio_mgr.get_all_output_devices()
                current_name = next((d["name"] for d in all_devs if d["id"] == current_id), "不明")
                self.current_device_label.configure(text=f"現在: {current_name}")

                # Update slot active states
                for widget in self.slot_container.winfo_children():
                    if isinstance(widget, DeviceSlotButton):
                        if widget.device_info:
                            widget.set_active(widget.device_info["id"] == current_id)
        except Exception:
            pass
        self.after(3000, self._poll_default_device)

    def _get_assigned_slots(self):
        """デバイスが割り当てられているスロットのインデックスリストを取得"""
        slots = self.config.get("slots", [])
        return [i for i, s in enumerate(slots) if s is not None]

    def _get_current_slot_index(self):
        """現在アクティブなデバイスに対応するスロットのインデックスを返す"""
        current_id = self.audio_mgr.get_default_device_id()
        if not current_id:
            return -1
        slots = self.config.get("slots", [])
        for i, s in enumerate(slots):
            if s and s.get("id") == current_id:
                return i
        return -1

    def _switch_to_slot(self, slot_index):
        """指定スロットのデバイスに切り替え"""
        slots = self.config.get("slots", [])
        if slot_index < 0 or slot_index >= len(slots):
            return
        device_info = slots[slot_index]
        if device_info:
            self._on_slot_click(slot_index, device_info)

    def _on_arrow_right(self, event=None):
        """右矢印キー: 次の登録デバイスへ (末尾で0番に戻る)"""
        assigned = self._get_assigned_slots()
        if not assigned:
            return
        current = self._get_current_slot_index()
        if current in assigned:
            pos = assigned.index(current)
            next_pos = (pos + 1) % len(assigned)
        else:
            next_pos = 0
        self._switch_to_slot(assigned[next_pos])

    def _on_arrow_left(self, event=None):
        """左矢印キー: 前の登録デバイスへ (先頭で末尾に戻る)"""
        assigned = self._get_assigned_slots()
        if not assigned:
            return
        current = self._get_current_slot_index()
        if current in assigned:
            pos = assigned.index(current)
            prev_pos = (pos - 1) % len(assigned)
        else:
            prev_pos = len(assigned) - 1
        self._switch_to_slot(assigned[prev_pos])

    def _register_global_hotkeys(self):
        """グローバルホットキーを登録 (Ctrl+Alt+矢印)"""
        try:
            keyboard.add_hotkey("ctrl+alt+right", lambda: self.after(0, self._on_arrow_right))
            keyboard.add_hotkey("ctrl+alt+left", lambda: self.after(0, self._on_arrow_left))
            self._show_status("🌐  グローバルホットキー有効: Ctrl+Alt+←→")
        except Exception as e:
            print(f"Global hotkey registration failed: {e}")
            self._show_status("⚠  グローバルホットキーの登録に失敗しました")

    def _unregister_global_hotkeys(self):
        """グローバルホットキーを解除"""
        try:
            keyboard.unhook_all_hotkeys()
        except Exception:
            pass

    def _on_close(self):
        """アプリ終了時のクリーンアップ"""
        self._unregister_global_hotkeys()
        self.destroy()


# ============================================================
# Entry Point
# ============================================================

def main():
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")

    app = AudioSwitcherApp()
    app.mainloop()


if __name__ == "__main__":
    main()
