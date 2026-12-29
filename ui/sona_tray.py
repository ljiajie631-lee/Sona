"""Refresh the Windows notification icon tooltip independently of window titles."""
import ctypes as c
from ctypes import wintypes as w

TITLE = "Sona"

class NotifyIcon(c.Structure):
    _fields_ = [
        ("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT),
        ("uFlags", w.UINT), ("callback", w.UINT), ("icon", w.HICON),
        ("tip", w.WCHAR * 128), ("state", w.DWORD), ("mask", w.DWORD),
        ("info", w.WCHAR * 256), ("version", w.UINT), ("title", w.WCHAR * 64),
        ("infoFlags", w.DWORD), ("guid", c.c_byte * 16), ("balloon", w.HICON)
    ]

def refresh(hwnd):
    send = c.windll.shell32.Shell_NotifyIconW
    send.argtypes = [w.DWORD, c.POINTER(NotifyIcon)]
    send.restype = w.BOOL
    data = NotifyIcon(cbSize=c.sizeof(NotifyIcon), hWnd=hwnd, uID=1,
                      uFlags=0x04 | 0x80, tip=TITLE)
    return bool(send(1, c.byref(data)))


def refresh_installed(root):
    """Confirm the notification belongs to this installation before updating it."""
    from pathlib import Path
    u, k = c.windll.user32, c.windll.kernel32
    u.FindWindowW.argtypes = [w.LPCWSTR, w.LPCWSTR]
    u.FindWindowW.restype = w.HWND
    u.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    k.OpenProcess.restype = w.HANDLE
    k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
    k.CloseHandle.argtypes = [w.HANDLE]
    hwnd = u.FindWindowW("sona tray", None) or u.FindWindowW("sayhand tray", None)
    pid = w.DWORD()
    if not hwnd or not u.GetWindowThreadProcessId(hwnd, c.byref(pid)):
        raise RuntimeError("未找到 Sona 托盘窗口")
    handle = k.OpenProcess(0x1000, False, pid.value)
    if not handle:
        raise c.WinError()
    try:
        buf = c.create_unicode_buffer(32768)
        length = w.DWORD(len(buf))
        if not k.QueryFullProcessImageNameW(handle, 0, buf, c.byref(length)):
            raise c.WinError()
        if Path(buf.value) != root / "sayhand_bin" / "sayhand.exe":
            raise RuntimeError("托盘中的程序并非本项目当前版本")
        if not refresh(hwnd):
            raise c.WinError()
    finally:
        k.CloseHandle(handle)
