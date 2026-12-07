import ctypes
import json
import os
import queue
import sys
import threading
import time
from ctypes import wintypes

from .windows_raw_input import PID, VID, RawInputScanAssembler, is_reader_device_path


WM_INPUT = 0x00FF
WM_INPUT_DEVICE_CHANGE = 0x00FE
WM_PAINT = 0x000F
WM_TIMER = 0x0113
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_APP_COMMAND = 0x8001
RIDEV_DEVNOTIFY = 0x00002000
RID_INPUT = 0x10000003
RIDI_DEVICENAME = 0x20000007
RIM_TYPEKEYBOARD = 1
RI_KEY_BREAK = 0x0001
GIDC_ARRIVAL = 1
GIDC_REMOVAL = 2
TIMER_ID = 1
TIMER_INTERVAL_MS = 50
WINDOW_CLASS = "SmartRfidRawInputWindow"
WINDOW_TITLE = "Smart RFID Raw Input - Disarmed"
DT_LEFT = 0x00000000
DT_TOP = 0x00000000
DT_WORDBREAK = 0x00000010


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
        ("dwFlags", wintypes.DWORD),
        ("hwndTarget", wintypes.HWND),
    ]


class RAWINPUTDEVICELIST(ctypes.Structure):
    _fields_ = [
        ("hDevice", wintypes.HANDLE),
        ("dwType", wintypes.DWORD),
    ]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wintypes.DWORD),
        ("dwSize", wintypes.DWORD),
        ("hDevice", wintypes.HANDLE),
        ("wParam", ctypes.c_size_t),
    ]


class RAWKEYBOARD(ctypes.Structure):
    _fields_ = [
        ("MakeCode", wintypes.USHORT),
        ("Flags", wintypes.USHORT),
        ("Reserved", wintypes.USHORT),
        ("VKey", wintypes.USHORT),
        ("Message", wintypes.UINT),
        ("ExtraInformation", wintypes.ULONG),
    ]


class RAWINPUTUNION(ctypes.Union):
    _fields_ = [("keyboard", RAWKEYBOARD)]


class RAWINPUT(ctypes.Structure):
    _fields_ = [
        ("header", RAWINPUTHEADER),
        ("data", RAWINPUTUNION),
    ]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", wintypes.HDC),
        ("fErase", wintypes.BOOL),
        ("rcPaint", RECT),
        ("fRestore", wintypes.BOOL),
        ("fIncUpdate", wintypes.BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(
    LRESULT,
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
)


def _configure_win32_signatures():
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.RegisterClassW.restype = wintypes.ATOM
    user32.RegisterRawInputDevices.argtypes = [
        ctypes.POINTER(RAWINPUTDEVICE),
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.RegisterRawInputDevices.restype = wintypes.BOOL
    user32.GetRawInputDeviceList.argtypes = [
        ctypes.POINTER(RAWINPUTDEVICELIST),
        ctypes.POINTER(wintypes.UINT),
        wintypes.UINT,
    ]
    user32.GetRawInputDeviceList.restype = wintypes.UINT
    user32.GetRawInputDeviceInfoW.argtypes = [
        wintypes.HANDLE,
        wintypes.UINT,
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.UINT),
    ]
    user32.GetRawInputDeviceInfoW.restype = wintypes.UINT
    user32.GetRawInputData.argtypes = [
        wintypes.HANDLE,
        wintypes.UINT,
        wintypes.LPVOID,
        ctypes.POINTER(wintypes.UINT),
        wintypes.UINT,
    ]
    user32.GetRawInputData.restype = wintypes.UINT
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HANDLE,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.SetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    user32.SetWindowTextW.restype = wintypes.BOOL
    user32.InvalidateRect.argtypes = [wintypes.HWND, wintypes.LPVOID, wintypes.BOOL]
    user32.InvalidateRect.restype = wintypes.BOOL
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetTimer.argtypes = [
        wintypes.HWND,
        ctypes.c_size_t,
        wintypes.UINT,
        wintypes.LPVOID,
    ]
    user32.SetTimer.restype = ctypes.c_size_t
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.UpdateWindow.argtypes = [wintypes.HWND]
    user32.UpdateWindow.restype = wintypes.BOOL
    user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.GetMessageW.restype = ctypes.c_int
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.DefWindowProcW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.DefWindowProcW.restype = LRESULT
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostQuitMessage.restype = None
    user32.PostMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.BeginPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
    user32.BeginPaint.restype = wintypes.HDC
    user32.EndPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
    user32.EndPaint.restype = wintypes.BOOL
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    user32.GetClientRect.restype = wintypes.BOOL
    user32.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(RECT), wintypes.HBRUSH]
    user32.FillRect.restype = ctypes.c_int
    user32.DrawTextW.argtypes = [
        wintypes.HDC,
        wintypes.LPCWSTR,
        ctypes.c_int,
        ctypes.POINTER(RECT),
        wintypes.UINT,
    ]
    user32.DrawTextW.restype = ctypes.c_int
    user32.GetSysColorBrush.argtypes = [ctypes.c_int]
    user32.GetSysColorBrush.restype = wintypes.HBRUSH
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    return user32, kernel32


def enumerate_raw_input_devices(user32=None):
    if user32 is None:
        user32, _ = _configure_win32_signatures()
    count = wintypes.UINT(0)
    entry_size = ctypes.sizeof(RAWINPUTDEVICELIST)
    result = user32.GetRawInputDeviceList(None, ctypes.byref(count), entry_size)
    if result == 0xFFFFFFFF:
        raise ctypes.WinError(ctypes.get_last_error())
    devices = (RAWINPUTDEVICELIST * count.value)()
    if count.value:
        actual = user32.GetRawInputDeviceList(
            devices, ctypes.byref(count), entry_size
        )
        if actual == 0xFFFFFFFF:
            raise ctypes.WinError(ctypes.get_last_error())
    paths = []
    for device in devices[:count.value]:
        if device.dwType != RIM_TYPEKEYBOARD:
            continue
        path = get_raw_input_device_name(user32, device.hDevice)
        if path and is_reader_device_path(path):
            paths.append(path)
    return sorted(set(paths))


def get_raw_input_device_name(user32, device_handle):
    character_count = wintypes.UINT(0)
    result = user32.GetRawInputDeviceInfoW(
        device_handle,
        RIDI_DEVICENAME,
        None,
        ctypes.byref(character_count),
    )
    if result == 0xFFFFFFFF:
        raise ctypes.WinError(ctypes.get_last_error())
    if not character_count.value:
        return ""
    buffer = ctypes.create_unicode_buffer(character_count.value + 1)
    result = user32.GetRawInputDeviceInfoW(
        device_handle,
        RIDI_DEVICENAME,
        buffer,
        ctypes.byref(character_count),
    )
    if result == 0xFFFFFFFF:
        raise ctypes.WinError(ctypes.get_last_error())
    return buffer.value


class RawInputWindow:
    def __init__(self):
        self.user32, self.kernel32 = _configure_win32_signatures()
        self.hwnd = None
        self._wndproc = WNDPROC(self._window_proc)
        self._commands = queue.Queue()
        self._reader_paths = set()
        self._armed = False
        self._purpose = None
        self._expires_at = None
        self._scan_emitted = False
        self._assembler = RawInputScanAssembler()
        self._scan_device_path = None

    @staticmethod
    def _emit(payload):
        sys.stdout.write(json.dumps(payload, separators=(",", ":")) + "\n")
        sys.stdout.flush()

    def _refresh_devices(self):
        try:
            paths = set(enumerate_raw_input_devices(self.user32))
        except OSError as exc:
            self._emit({"type": "error", "message": "Raw Input enumeration failed: {}".format(exc)})
            paths = set()
        changed = paths != self._reader_paths
        self._reader_paths = paths
        if changed and self._armed and not paths:
            self._set_capture_state(False)
        self._emit({
            "type": "status",
            "device_paths": sorted(paths),
            "capture_status": "ARMED_FOREGROUND_ONLY" if self._armed else "DISARMED",
        })

    def _set_capture_state(self, armed, purpose=None, expires_at=None):
        if armed and not self._reader_paths:
            self._emit({"type": "error", "message": "Raw Input does not enumerate VID 34BF / PID FF03"})
            return
        self._armed = armed
        self._purpose = purpose if armed else None
        self._expires_at = float(expires_at) if armed and expires_at else None
        self._scan_emitted = False
        self._assembler.reset()
        self._scan_device_path = None
        if self.hwnd:
            title = (
                "Smart RFID Raw Input - ARMED, waiting for RFID"
                if armed
                else WINDOW_TITLE
            )
            self.user32.SetWindowTextW(self.hwnd, title)
            self.user32.InvalidateRect(self.hwnd, None, True)
        self._emit({
            "type": "capture",
            "status": "ARMED_FOREGROUND_ONLY" if armed else "DISARMED",
            "purpose": self._purpose,
        })

    def _disarm(self, reason=None):
        self._set_capture_state(False)
        if reason:
            self._emit({"type": "error", "message": reason})

    def _read_raw_keyboard(self, raw_handle):
        data_size = wintypes.UINT(0)
        header_size = ctypes.sizeof(RAWINPUTHEADER)
        result = self.user32.GetRawInputData(
            raw_handle,
            RID_INPUT,
            None,
            ctypes.byref(data_size),
            header_size,
        )
        if result == 0xFFFFFFFF or not data_size.value:
            return None
        buffer = ctypes.create_string_buffer(data_size.value)
        result = self.user32.GetRawInputData(
            raw_handle,
            RID_INPUT,
            buffer,
            ctypes.byref(data_size),
            header_size,
        )
        if result == 0xFFFFFFFF or result != data_size.value:
            return None
        return ctypes.cast(buffer, ctypes.POINTER(RAWINPUT)).contents

    def _handle_input(self, raw_handle):
        try:
            if not self._armed or (
                self._scan_emitted and self._purpose != "BOX_CREATION"
            ):
                return
            if self._expires_at is not None and time.time() >= self._expires_at:
                self._disarm("Raw Input capture arm expired")
                return
            if self.user32.GetForegroundWindow() != self.hwnd:
                return
            raw_input = self._read_raw_keyboard(raw_handle)
            if not raw_input or raw_input.header.dwType != RIM_TYPEKEYBOARD:
                return
            device_path = get_raw_input_device_name(
                self.user32,
                raw_input.header.hDevice,
            )
            if not is_reader_device_path(device_path) or device_path not in self._reader_paths:
                return
            keyboard = raw_input.data.keyboard
            if keyboard.Flags & RI_KEY_BREAK:
                return
            now = time.monotonic()
            had_pending = self._assembler.has_pending
            result = self._assembler.key_down(keyboard.VKey, now)
            if result:
                self._emit_scan(result, self._scan_device_path or device_path)
            elif had_pending and not self._assembler.has_pending:
                self._scan_device_path = None
                self._emit({
                    "type": "scan_error",
                    "message": "Incomplete or invalid RFID UID rejected",
                    "scan_timestamp": time.time(),
                    "device_path": device_path,
                    "vid": "{:04X}".format(VID),
                    "pid": "{:04X}".format(PID),
                    "purpose": self._purpose,
                })
            elif self._assembler.has_pending:
                if not had_pending:
                    self._scan_device_path = device_path
                elif self._scan_device_path != device_path:
                    self._assembler.reset()
                    self._scan_device_path = None
        except (OSError, ValueError, ctypes.ArgumentError) as exc:
            self._emit({"type": "error", "message": "Raw Input read failed: {}".format(exc)})

    def _emit_scan(self, result, device_path):
        continuous = self._purpose == "BOX_CREATION"
        if not self._armed or (self._scan_emitted and not continuous):
            return
        self._scan_emitted = not continuous
        self._assembler.reset()
        self._emit({
            "type": "capture",
            "status": "ARMED_FOREGROUND_ONLY" if continuous else "SCAN_PENDING",
            "purpose": self._purpose,
        })
        self._scan_device_path = None
        self._emit({
            "type": "scan",
            "uid": result["uid"],
            "scan_timestamp": time.time(),
            "device_path": device_path,
            "vid": "{:04X}".format(VID),
            "pid": "{:04X}".format(PID),
            "purpose": self._purpose,
        })

    def _process_commands(self):
        while True:
            try:
                command = self._commands.get_nowait()
            except queue.Empty:
                return
            name = command.get("command")
            if name == "arm":
                self._set_capture_state(
                    True,
                    command.get("purpose"),
                    command.get("expires_at"),
                )
            elif name == "disarm":
                self._set_capture_state(False)
            elif name == "shutdown":
                self.user32.DestroyWindow(self.hwnd)
                return

    def _window_proc(self, hwnd, message, wparam, lparam):
        if message == WM_INPUT:
            self._handle_input(lparam)
            return self.user32.DefWindowProcW(hwnd, message, wparam, lparam)
        if message == WM_INPUT_DEVICE_CHANGE:
            self._refresh_devices()
            return 0
        if message == WM_TIMER:
            if (
                self._armed
                and self._expires_at is not None
                and time.time() >= self._expires_at
            ):
                self._disarm("Raw Input capture arm expired")
                return 0
            was_pending = self._assembler.has_pending
            result = self._assembler.flush_if_idle(time.monotonic())
            if result and self._scan_device_path:
                self._emit_scan(result, self._scan_device_path)
            elif was_pending and not self._assembler.has_pending:
                error_path = self._scan_device_path
                self._scan_device_path = None
                self._emit({
                    "type": "scan_error",
                    "message": "Incomplete or invalid RFID UID rejected",
                    "scan_timestamp": time.time(),
                    "device_path": error_path,
                    "vid": "{:04X}".format(VID),
                    "pid": "{:04X}".format(PID),
                    "purpose": self._purpose,
                })
            return 0
        if message == WM_PAINT:
            paint = PAINTSTRUCT()
            hdc = self.user32.BeginPaint(hwnd, ctypes.byref(paint))
            rect = RECT()
            self.user32.GetClientRect(hwnd, ctypes.byref(rect))
            self.user32.FillRect(
                hdc,
                ctypes.byref(rect),
                self.user32.GetSysColorBrush(5),
            )
            if self._armed:
                text = (
                    "Raw Input is ARMED for {} and waiting for RFID.\n"
                    "Keep this window in the foreground; scanning continues until DISARM.\n"
                    "Only keyboard events from VID 34BF / PID FF03 are accepted."
                ).format(self._purpose)
            else:
                text = (
                    "Raw Input is DISARMED.\n"
                    "Arm a scan in the Flask page, activate this window, then scan.\n"
                    "Laptop and unrelated keyboard input is ignored."
                )
            self.user32.DrawTextW(
                hdc,
                text,
                -1,
                ctypes.byref(rect),
                DT_LEFT | DT_TOP | DT_WORDBREAK,
            )
            self.user32.EndPaint(hwnd, ctypes.byref(paint))
            return 0
        if message == WM_APP_COMMAND:
            self._process_commands()
            return 0
        if message == WM_CLOSE:
            self.user32.DestroyWindow(hwnd)
            return 0
        if message == WM_DESTROY:
            self.user32.PostQuitMessage(0)
            return 0
        return self.user32.DefWindowProcW(hwnd, message, wparam, lparam)

    def _create_window(self):
        instance = self.kernel32.GetModuleHandleW(None)
        window_class = WNDCLASSW()
        window_class.lpfnWndProc = ctypes.cast(self._wndproc, ctypes.c_void_p)
        window_class.hInstance = instance
        window_class.lpszClassName = WINDOW_CLASS
        atom = self.user32.RegisterClassW(ctypes.byref(window_class))
        if not atom and ctypes.get_last_error() != 1410:
            raise ctypes.WinError(ctypes.get_last_error())
        style = 0x00CF0000
        self.hwnd = self.user32.CreateWindowExW(
            0,
            WINDOW_CLASS,
            WINDOW_TITLE,
            style,
            100,
            100,
            520,
            150,
            None,
            None,
            instance,
            None,
        )
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        devices = (RAWINPUTDEVICE * 1)()
        devices[0] = RAWINPUTDEVICE(
            0x01,
            0x06,
            RIDEV_DEVNOTIFY,
            self.hwnd,
        )
        if not self.user32.RegisterRawInputDevices(
            devices,
            1,
            ctypes.sizeof(RAWINPUTDEVICE),
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        self.user32.SetTimer(self.hwnd, TIMER_ID, TIMER_INTERVAL_MS, None)
        self.user32.ShowWindow(self.hwnd, 4)
        self.user32.UpdateWindow(self.hwnd)

    def run(self):
        self._create_window()
        self._refresh_devices()
        message = wintypes.MSG()
        while True:
            result = self.user32.GetMessageW(
                ctypes.byref(message), None, 0, 0
            )
            if result <= 0:
                break
            self.user32.TranslateMessage(ctypes.byref(message))
            self.user32.DispatchMessageW(ctypes.byref(message))
        return 0

    def queue_command(self, command):
        self._commands.put(command)
        if self.hwnd:
            self.user32.PostMessageW(self.hwnd, WM_APP_COMMAND, 0, 0)


def _read_commands(window):
    for line in sys.stdin:
        try:
            command = json.loads(line)
        except (TypeError, ValueError):
            continue
        window.queue_command(command)
        if command.get("command") == "shutdown":
            return


def main():
    if os.name != "nt":
        print(json.dumps({
            "type": "error",
            "message": "Windows Raw Input helper is available only on Windows",
        }), flush=True)
        return 1
    try:
        window = RawInputWindow()
        input_thread = threading.Thread(
            target=_read_commands,
            args=(window,),
            name="raw-input-commands",
            daemon=True,
        )
        input_thread.start()
        return window.run()
    except Exception as exc:
        print(json.dumps({"type": "error", "message": str(exc)}), flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
