"""Unified, 64-bit-safe Win32, GDI, GDI+ and DWM bindings. Standard library only."""
import ctypes as C
from ctypes import wintypes as W

PTR = C.c_void_p
UINT_PTR = C.c_size_t
LRESULT = C.c_ssize_t
F = C.c_float
WNDPROC = C.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, UINT_PTR, LRESULT)
MONITORENUMPROC = C.WINFUNCTYPE(W.BOOL, W.HANDLE, W.HDC, C.POINTER(W.RECT), LRESULT)
WNDENUMPROC = C.WINFUNCTYPE(W.BOOL, W.HWND, LRESULT)


class WNDCLASS(C.Structure):
    _fields_ = [
        ("style", W.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", C.c_int),
        ("cbWndExtra", C.c_int), ("hInstance", W.HINSTANCE), ("hIcon", W.HICON),
        ("hCursor", W.HANDLE), ("hbrBackground", W.HBRUSH),
        ("lpszMenuName", W.LPCWSTR), ("lpszClassName", W.LPCWSTR),
    ]


class PAINTSTRUCT(C.Structure):
    _fields_ = [
        ("hdc", W.HDC), ("fErase", W.BOOL), ("rcPaint", W.RECT),
        ("fRestore", W.BOOL), ("fIncUpdate", W.BOOL), ("rgbReserved", W.BYTE * 32),
    ]


class TRACKMOUSEEVENT(C.Structure):
    _fields_ = [
        ("cbSize", W.DWORD), ("dwFlags", W.DWORD),
        ("hwndTrack", W.HWND), ("dwHoverTime", W.DWORD),
    ]


class MONITORINFO(C.Structure):
    _fields_ = [
        ("cbSize", W.DWORD), ("rcMonitor", W.RECT),
        ("rcWork", W.RECT), ("dwFlags", W.DWORD),
    ]


class STARTUP(C.Structure):
    _fields_ = [
        ("version", W.UINT), ("callback", PTR),
        ("no_thread", W.BOOL), ("no_codecs", W.BOOL),
    ]


class BITMAPDATA(C.Structure):
    _fields_ = [
        ("Width", W.UINT), ("Height", W.UINT), ("Stride", C.c_int),
        ("PixelFormat", C.c_int), ("Scan0", PTR), ("Reserved", UINT_PTR),
    ]


class GDIRECT(C.Structure):
    _fields_ = [("X", C.c_int), ("Y", C.c_int), ("Width", C.c_int), ("Height", C.c_int)]


class RectF(C.Structure):
    _fields_ = [("X", F), ("Y", F), ("Width", F), ("Height", F)]


class BITMAPINFO(C.Structure):
    _fields_ = [
        ("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG),
        ("biPlanes", W.WORD), ("biBitCount", W.WORD), ("biCompression", W.DWORD),
        ("biSizeImage", W.DWORD), ("biXPelsPerMeter", W.LONG),
        ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD), ("biClrImportant", W.DWORD),
    ]


class BLEND(C.Structure):
    _fields_ = [
        ("BlendOp", W.BYTE), ("BlendFlags", W.BYTE),
        ("SourceConstantAlpha", W.BYTE), ("AlphaFormat", W.BYTE),
    ]


class GUID(C.Structure):
    _fields_ = [("a", W.DWORD), ("b", W.WORD), ("c", W.WORD), ("d", W.BYTE * 8)]


class NOTIFYICONDATA(C.Structure):
    _fields_ = [
        ("cbSize", W.DWORD), ("hWnd", W.HWND), ("uID", W.UINT),
        ("uFlags", W.UINT), ("uCallbackMessage", W.UINT), ("hIcon", W.HICON),
        ("szTip", W.WCHAR * 128), ("dwState", W.DWORD), ("dwStateMask", W.DWORD),
        ("szInfo", W.WCHAR * 256), ("uVersion", W.UINT), ("szInfoTitle", W.WCHAR * 64),
        ("dwInfoFlags", W.DWORD), ("guidItem", GUID), ("hBalloonIcon", W.HICON),
    ]


class MARGINS(C.Structure):
    _fields_ = [
        ("cxLeftWidth", C.c_int), ("cxRightWidth", C.c_int),
        ("cyTopHeight", C.c_int), ("cyBottomHeight", C.c_int),
    ]


user = C.WinDLL("user32", use_last_error=True)
gdi = C.WinDLL("gdi32", use_last_error=True)
kernel = C.WinDLL("kernel32", use_last_error=True)
shell = C.WinDLL("shell32", use_last_error=True)
gdip = C.WinDLL("gdiplus")
dwm = C.WinDLL("dwmapi")


def bind(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.restype, fn.argtypes = result, list(args)
    return fn


# Kernel32
bind(kernel, "GetModuleHandleW", W.HMODULE, W.LPCWSTR)
bind(kernel, "CreateMutexW", W.HANDLE, PTR, W.BOOL, W.LPCWSTR)
bind(kernel, "CloseHandle", W.BOOL, W.HANDLE)
bind(kernel, "GetCurrentProcess", W.HANDLE)
bind(kernel, "GetCurrentProcessId", W.DWORD)

# User32
bind(user, "RegisterClassW", W.ATOM, C.POINTER(WNDCLASS))
bind(user, "UnregisterClassW", W.BOOL, W.LPCWSTR, W.HINSTANCE)
bind(user, "CreateWindowExW", W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
     C.c_int, C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, PTR)
bind(user, "DefWindowProcW", LRESULT, W.HWND, W.UINT, UINT_PTR, LRESULT)
bind(user, "DestroyWindow", W.BOOL, W.HWND)
bind(user, "IsWindow", W.BOOL, W.HWND)
bind(user, "ShowWindow", W.BOOL, W.HWND, C.c_int)
bind(user, "IsWindowVisible", W.BOOL, W.HWND)
bind(user, "SetWindowPos", W.BOOL, W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT)
bind(user, "GetWindowRect", W.BOOL, W.HWND, C.POINTER(W.RECT))
bind(user, "GetClientRect", W.BOOL, W.HWND, C.POINTER(W.RECT))
bind(user, "GetForegroundWindow", W.HWND)
bind(user, "IsIconic", W.BOOL, W.HWND)
bind(user, "GetClassNameW", C.c_int, W.HWND, W.LPWSTR, C.c_int)
bind(user, "GetWindowThreadProcessId", W.DWORD, W.HWND, C.POINTER(W.DWORD))
bind(user, "SetWindowTextW", W.BOOL, W.HWND, W.LPCWSTR)
bind(user, "GetMessageW", C.c_int, C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT)
bind(user, "PeekMessageW", W.BOOL, C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT)
bind(user, "TranslateMessage", W.BOOL, C.POINTER(W.MSG))
bind(user, "DispatchMessageW", LRESULT, C.POINTER(W.MSG))
bind(user, "PostQuitMessage", None, C.c_int)
bind(user, "PostMessageW", W.BOOL, W.HWND, W.UINT, UINT_PTR, LRESULT)
bind(user, "SendMessageW", LRESULT, W.HWND, W.UINT, UINT_PTR, LRESULT)
bind(user, "SetTimer", UINT_PTR, W.HWND, UINT_PTR, W.UINT, PTR)
bind(user, "KillTimer", W.BOOL, W.HWND, UINT_PTR)
bind(user, "GetCursorPos", W.BOOL, C.POINTER(W.POINT))
bind(user, "WindowFromPoint", W.HWND, W.POINT)
bind(user, "SetCapture", W.HWND, W.HWND)
bind(user, "ReleaseCapture", W.BOOL)
bind(user, "TrackMouseEvent", W.BOOL, C.POINTER(TRACKMOUSEEVENT))
bind(user, "GetAsyncKeyState", W.SHORT, C.c_int)
bind(user, "GetDC", W.HDC, W.HWND)
bind(user, "ReleaseDC", C.c_int, W.HWND, W.HDC)
bind(user, "BeginPaint", W.HDC, W.HWND, C.POINTER(PAINTSTRUCT))
bind(user, "EndPaint", W.BOOL, W.HWND, C.POINTER(PAINTSTRUCT))
bind(user, "InvalidateRect", W.BOOL, W.HWND, PTR, W.BOOL)
bind(user, "UpdateLayeredWindow", W.BOOL, W.HWND, W.HDC, C.POINTER(W.POINT),
     C.POINTER(W.SIZE), W.HDC, C.POINTER(W.POINT), W.DWORD, C.POINTER(BLEND), W.DWORD)
bind(user, "LoadCursorW", W.HANDLE, W.HINSTANCE, PTR)
bind(user, "SetCursor", W.HANDLE, W.HANDLE)
bind(user, "LoadIconW", W.HICON, W.HINSTANCE, PTR)
bind(user, "LoadImageW", W.HANDLE, W.HINSTANCE, W.LPCWSTR, W.UINT, C.c_int, C.c_int, W.UINT)
bind(user, "GetWindowLongPtrW", LRESULT, W.HWND, C.c_int)
bind(user, "SetWindowLongPtrW", LRESULT, W.HWND, C.c_int, LRESULT)
bind(user, "IsChild", W.BOOL, W.HWND, W.HWND)
bind(user, "GetFocus", W.HWND)
bind(user, "SetFocus", W.HWND, W.HWND)
bind(user, "RedrawWindow", W.BOOL, W.HWND, PTR, W.HANDLE, W.UINT)
bind(user, "ClientToScreen", W.BOOL, W.HWND, C.POINTER(W.POINT))
bind(user, "ScreenToClient", W.BOOL, W.HWND, C.POINTER(W.POINT))
bind(user, "SetWindowRgn", C.c_int, W.HWND, W.HANDLE, W.BOOL)
bind(user, "MessageBeep", W.BOOL, W.UINT)
bind(user, "DestroyIcon", W.BOOL, W.HICON)
bind(user, "CreatePopupMenu", W.HMENU)
bind(user, "AppendMenuW", W.BOOL, W.HMENU, W.UINT, UINT_PTR, W.LPCWSTR)
bind(user, "TrackPopupMenu", W.BOOL, W.HMENU, W.UINT, C.c_int, C.c_int, C.c_int, W.HWND, PTR)
bind(user, "DestroyMenu", W.BOOL, W.HMENU)
bind(user, "SetForegroundWindow", W.BOOL, W.HWND)
bind(user, "MonitorFromPoint", W.HANDLE, W.POINT, W.DWORD)
bind(user, "GetMonitorInfoW", W.BOOL, W.HANDLE, C.POINTER(MONITORINFO))
bind(user, "GetDpiForWindow", W.UINT, W.HWND)
bind(user, "EnumDisplayMonitors", W.BOOL, W.HDC, PTR, MONITORENUMPROC, LRESULT)
bind(user, "EnumWindows", W.BOOL, WNDENUMPROC, LRESULT)
bind(user, "RegisterHotKey", W.BOOL, W.HWND, C.c_int, W.UINT, W.UINT)
bind(user, "UnregisterHotKey", W.BOOL, W.HWND, C.c_int)
bind(user, "RegisterWindowMessageW", W.UINT, W.LPCWSTR)
bind(user, "MessageBoxW", C.c_int, W.HWND, W.LPCWSTR, W.LPCWSTR, W.UINT)
bind(user, "GetGuiResources", W.DWORD, W.HANDLE, W.DWORD)

# GDI32
bind(gdi, "CreateCompatibleDC", W.HDC, W.HDC)
bind(gdi, "DeleteDC", W.BOOL, W.HDC)
bind(gdi, "BitBlt", W.BOOL, W.HDC, C.c_int, C.c_int, C.c_int, C.c_int, W.HDC, C.c_int, C.c_int, W.DWORD)
bind(gdi, "CreateDIBSection", W.HBITMAP, W.HDC, C.POINTER(BITMAPINFO), W.UINT, C.POINTER(PTR), W.HANDLE, W.DWORD)
bind(gdi, "SelectObject", W.HANDLE, W.HDC, W.HANDLE)
bind(gdi, "DeleteObject", W.BOOL, W.HANDLE)
bind(gdi, "CreateRectRgn", W.HANDLE, C.c_int, C.c_int, C.c_int, C.c_int)
bind(gdi, "CreateRoundRectRgn", W.HANDLE, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int, C.c_int)
bind(gdi, "CreateFontW", W.HFONT, *([C.c_int] * 5), *([W.DWORD] * 8), W.LPCWSTR)
bind(gdi, "SetBkMode", C.c_int, W.HDC, C.c_int)
bind(gdi, "SetBkColor", W.DWORD, W.HDC, W.DWORD)
bind(gdi, "SetTextColor", W.DWORD, W.HDC, W.DWORD)
bind(gdi, "CreateSolidBrush", W.HBRUSH, W.DWORD)

# Shell32 & DWM
bind(shell, "Shell_NotifyIconW", W.BOOL, W.DWORD, C.POINTER(NOTIFYICONDATA))
bind(shell, "SetCurrentProcessExplicitAppUserModelID", W.LONG, W.LPCWSTR)
bind(dwm, "DwmGetWindowAttribute", W.LONG, W.HWND, W.DWORD, PTR, W.DWORD)
bind(dwm, "DwmSetWindowAttribute", W.LONG, W.HWND, W.DWORD, PTR, W.DWORD)
bind(dwm, "DwmExtendFrameIntoClientArea", W.LONG, W.HWND, C.POINTER(MARGINS))

# GDI+ (single central binding location for the entire application)
for _name, _res, _args in (
    ("GdiplusStartup", C.c_int, [C.POINTER(UINT_PTR), C.POINTER(STARTUP), PTR]),
    ("GdiplusShutdown", None, [UINT_PTR]),
    ("GdipCreateBitmapFromFile", C.c_int, [W.LPCWSTR, C.POINTER(PTR)]),
    ("GdipCreateBitmapFromScan0", C.c_int, [C.c_int, C.c_int, C.c_int, C.c_int, PTR, C.POINTER(PTR)]),
    ("GdipDisposeImage", C.c_int, [PTR]),
    ("GdipGetImageWidth", C.c_int, [PTR, C.POINTER(W.UINT)]),
    ("GdipGetImageHeight", C.c_int, [PTR, C.POINTER(W.UINT)]),
    ("GdipImageRotateFlip", C.c_int, [PTR, C.c_int]),
    ("GdipBitmapLockBits", C.c_int, [PTR, C.POINTER(GDIRECT), W.UINT, C.c_int, C.POINTER(BITMAPDATA)]),
    ("GdipBitmapUnlockBits", C.c_int, [PTR, C.POINTER(BITMAPDATA)]),
    ("GdipGetImageGraphicsContext", C.c_int, [PTR, C.POINTER(PTR)]),
    ("GdipDeleteGraphics", C.c_int, [PTR]),
    ("GdipGraphicsClear", C.c_int, [PTR, W.DWORD]),
    ("GdipSetSmoothingMode", C.c_int, [PTR, C.c_int]),
    ("GdipSetTextRenderingHint", C.c_int, [PTR, C.c_int]),
    ("GdipSetInterpolationMode", C.c_int, [PTR, C.c_int]),
    ("GdipSetPixelOffsetMode", C.c_int, [PTR, C.c_int]),
    ("GdipScaleWorldTransform", C.c_int, [PTR, F, F, C.c_int]),
    ("GdipDrawImageRectI", C.c_int, [PTR, PTR, C.c_int, C.c_int, C.c_int, C.c_int]),
    ("GdipSetClipRect", C.c_int, [PTR, F, F, F, F, C.c_int]),
    ("GdipResetClip", C.c_int, [PTR]),
    ("GdipCreateSolidFill", C.c_int, [W.DWORD, C.POINTER(PTR)]),
    ("GdipDeleteBrush", C.c_int, [PTR]),
    ("GdipCreatePen1", C.c_int, [W.DWORD, F, C.c_int, C.POINTER(PTR)]),
    ("GdipSetPenStartCap", C.c_int, [PTR, C.c_int]),
    ("GdipSetPenEndCap", C.c_int, [PTR, C.c_int]),
    ("GdipSetPenLineJoin", C.c_int, [PTR, C.c_int]),
    ("GdipDeletePen", C.c_int, [PTR]),
    ("GdipCreatePath", C.c_int, [C.c_int, C.POINTER(PTR)]),
    ("GdipAddPathArc", C.c_int, [PTR, F, F, F, F, F, F]),
    ("GdipAddPathLine", C.c_int, [PTR, F, F, F, F]),
    ("GdipClosePathFigure", C.c_int, [PTR]),
    ("GdipFillPath", C.c_int, [PTR, PTR, PTR]),
    ("GdipDrawPath", C.c_int, [PTR, PTR, PTR]),
    ("GdipDeletePath", C.c_int, [PTR]),
    ("GdipFillRectangle", C.c_int, [PTR, PTR, F, F, F, F]),
    ("GdipFillEllipse", C.c_int, [PTR, PTR, F, F, F, F]),
    ("GdipDrawEllipse", C.c_int, [PTR, PTR, F, F, F, F]),
    ("GdipDrawLine", C.c_int, [PTR, PTR, F, F, F, F]),
    ("GdipDrawArc", C.c_int, [PTR, PTR, F, F, F, F, F, F]),
    ("GdipCreateFontFamilyFromName", C.c_int, [W.LPCWSTR, PTR, C.POINTER(PTR)]),
    ("GdipGetGenericFontFamilySansSerif", C.c_int, [C.POINTER(PTR)]),
    ("GdipDeleteFontFamily", C.c_int, [PTR]),
    ("GdipCreateFont", C.c_int, [PTR, F, C.c_int, C.c_int, C.POINTER(PTR)]),
    ("GdipDeleteFont", C.c_int, [PTR]),
    ("GdipCreateStringFormat", C.c_int, [C.c_int, C.c_int, C.POINTER(PTR)]),
    ("GdipDeleteStringFormat", C.c_int, [PTR]),
    ("GdipSetStringFormatAlign", C.c_int, [PTR, C.c_int]),
    ("GdipSetStringFormatLineAlign", C.c_int, [PTR, C.c_int]),
    ("GdipSetStringFormatTrimming", C.c_int, [PTR, C.c_int]),
    ("GdipSetStringFormatFlags", C.c_int, [PTR, C.c_int]),
    ("GdipDrawString", C.c_int, [PTR, W.LPCWSTR, C.c_int, PTR, C.POINTER(RectF), PTR, PTR]),
    ("GdipMeasureString", C.c_int, [PTR, W.LPCWSTR, C.c_int, PTR, C.POINTER(RectF), PTR,
                                    C.POINTER(RectF), C.POINTER(C.c_int), C.POINTER(C.c_int)]),
):
    bind(gdip, _name, _res, *_args)


def checked(value):
    if not value:
        raise C.WinError(C.get_last_error())
    return value


def gdicheck(status):
    if status:
        raise RuntimeError(f"GDI+ error {status}")


def apply_dwm_chrome(hwnd, dark: bool = False, rounded: bool = True, border_color: int | None = None):
    """Best-effort Windows 11 DWM rounded corners, dark frame, and soft drop shadow."""
    try:
        dark_val = C.c_int(1 if dark else 0)
        dwm.DwmSetWindowAttribute(hwnd, 20, C.byref(dark_val), C.sizeof(dark_val))
        if rounded:
            pref = C.c_int(2)  # DWMWCP_ROUND
            dwm.DwmSetWindowAttribute(hwnd, 33, C.byref(pref), C.sizeof(pref))
        if border_color is not None:
            # COLORREF is 0x00BBGGRR
            bc = W.DWORD(border_color)
            dwm.DwmSetWindowAttribute(hwnd, 34, C.byref(bc), C.sizeof(bc))
        margins = MARGINS(1, 1, 1, 1)
        dwm.DwmExtendFrameIntoClientArea(hwnd, C.byref(margins))
    except Exception:
        pass  # Gracefully degrades on Windows 10.


def work_area(x, y):
    info = MONITORINFO(cbSize=C.sizeof(MONITORINFO))
    checked(user.GetMonitorInfoW(user.MonitorFromPoint(W.POINT(int(x), int(y)), 2), C.byref(info)))
    r = info.rcWork
    return r.left, r.top, r.right, r.bottom


def monitor_layout():
    result = []
    dpi_query = bind(C.WinDLL("shcore"), "GetDpiForMonitor", W.LONG,
                     W.HANDLE, C.c_int, C.POINTER(W.UINT), C.POINTER(W.UINT))

    @MONITORENUMPROC
    def collect(handle, dc, rect, param):
        info = MONITORINFO(cbSize=C.sizeof(MONITORINFO))
        if not user.GetMonitorInfoW(handle, C.byref(info)):
            return False

        def bounds(r):
            return [r.left, r.top, r.right, r.bottom]

        dx, dy = W.UINT(), W.UINT()
        dpi = dx.value if dpi_query(handle, 0, C.byref(dx), C.byref(dy)) == 0 else None
        result.append({
            "bounds": bounds(info.rcMonitor),
            "work": bounds(info.rcWork),
            "primary": bool(info.dwFlags & 1),
            "dpi": dpi,
        })
        return True

    checked(user.EnumDisplayMonitors(None, None, collect, 0))
    return result


def foreground_fullscreen():
    """Detect whether another application's foreground window covers an entire monitor."""
    from ..core.scheduler import covers_monitor
    hwnd = user.GetForegroundWindow()
    if not hwnd:
        return None
    pid = W.DWORD()
    user.GetWindowThreadProcessId(hwnd, C.byref(pid))
    if pid.value == kernel.GetCurrentProcessId():
        return None
    if not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd):
        return False
    name = C.create_unicode_buffer(256)
    user.GetClassNameW(hwnd, name, len(name))
    if name.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
        return False
    cloaked = W.DWORD()
    if dwm.DwmGetWindowAttribute(hwnd, 14, C.byref(cloaked), C.sizeof(cloaked)) == 0 and cloaked.value:
        return False
    rect = W.RECT()
    if dwm.DwmGetWindowAttribute(hwnd, 9, C.byref(rect), C.sizeof(rect)) != 0:
        if not user.GetWindowRect(hwnd, C.byref(rect)):
            return None
    bounds = (rect.left, rect.top, rect.right, rect.bottom)
    client = W.RECT()
    origin = W.POINT()
    if not user.GetClientRect(hwnd, C.byref(client)) or not user.ClientToScreen(hwnd, C.byref(origin)):
        return None
    client_bounds = (origin.x, origin.y, origin.x + client.right, origin.y + client.bottom)
    return any(
        covers_monitor(bounds, m["bounds"]) and covers_monitor(client_bounds, m["bounds"])
        for m in monitor_layout()
    )


def window_bounds(hwnd):
    """Return visible DWM outer bounds (l, t, r, b) for an active non-iconic window, else None."""
    if not hwnd or not user.IsWindow(hwnd) or not user.IsWindowVisible(hwnd) or user.IsIconic(hwnd):
        return None
    cloaked = W.DWORD()
    if dwm.DwmGetWindowAttribute(hwnd, 14, C.byref(cloaked), C.sizeof(cloaked)) == 0 and cloaked.value:
        return None
    rect = W.RECT()
    if dwm.DwmGetWindowAttribute(hwnd, 9, C.byref(rect), C.sizeof(rect)) != 0:
        if not user.GetWindowRect(hwnd, C.byref(rect)):
            return None
    if rect.right <= rect.left or rect.bottom <= rect.top:
        return None
    return rect.left, rect.top, rect.right, rect.bottom


def visible_app_windows(limit=24):
    """Return top-down [(hwnd, (l, t, r, b)), ...] for normal visible windows without reading titles."""
    own_pid = kernel.GetCurrentProcessId()
    ignored = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow"}
    results = []

    @WNDENUMPROC
    def collect(hwnd, _):
        if len(results) >= limit:
            return False
        pid = W.DWORD()
        user.GetWindowThreadProcessId(hwnd, C.byref(pid))
        if pid.value == own_pid:
            return True
        if user.GetWindowLongPtrW(hwnd, -20) & 0x80:
            return True
        name = C.create_unicode_buffer(64)
        user.GetClassNameW(hwnd, name, len(name))
        if name.value in ignored:
            return True
        bounds = window_bounds(hwnd)
        if bounds:
            results.append((hwnd, bounds))
        return True

    user.EnumWindows(collect, 0)
    return results


class Imaging:
    """GDI+ lifecycle owner with fast native decoding and nearest-neighbor scaling."""

    def __init__(self):
        self.token = UINT_PTR()
        gdicheck(gdip.GdiplusStartup(C.byref(self.token), C.byref(STARTUP(1, None, False, False)), None))

    def decode(self, path):
        """Decode PNG to premultiplied BGRA (width, height, bytes)."""
        bitmap = PTR()
        gdicheck(gdip.GdipCreateBitmapFromFile(str(path), C.byref(bitmap)))
        try:
            w, h = W.UINT(), W.UINT()
            gdicheck(gdip.GdipGetImageWidth(bitmap, C.byref(w)))
            gdicheck(gdip.GdipGetImageHeight(bitmap, C.byref(h)))
            return w.value, h.value, self._extract_pargb(bitmap, w.value, h.value)
        finally:
            gdip.GdipDisposeImage(bitmap)

    def decode_scaled(self, path, scale: float, flip: bool):
        """Decode, optionally flip horizontally, and nearest-neighbor scale in native C++ GDI+."""
        src = PTR()
        gdicheck(gdip.GdipCreateBitmapFromFile(str(path), C.byref(src)))
        try:
            sw, sh = W.UINT(), W.UINT()
            gdicheck(gdip.GdipGetImageWidth(src, C.byref(sw)))
            gdicheck(gdip.GdipGetImageHeight(src, C.byref(sh)))
            w = max(1, round(sw.value * scale))
            h = max(1, round(sh.value * scale))
            if flip:
                gdicheck(gdip.GdipImageRotateFlip(src, 4))  # RotateNoneFlipX
            if w == sw.value and h == sh.value:
                return w, h, self._extract_pargb(src, w, h)
            dst, gfx = PTR(), PTR()
            gdicheck(gdip.GdipCreateBitmapFromScan0(w, h, 0, 0xE200B, None, C.byref(dst)))
            try:
                gdicheck(gdip.GdipGetImageGraphicsContext(dst, C.byref(gfx)))
                try:
                    gdip.GdipGraphicsClear(gfx, 0)
                    gdip.GdipSetInterpolationMode(gfx, 5)  # NearestNeighbor preserves crisp pixel art
                    gdip.GdipSetPixelOffsetMode(gfx, 4)    # PixelOffsetModeHalf avoids 0.5px drift
                    gdicheck(gdip.GdipDrawImageRectI(gfx, src, 0, 0, w, h))
                finally:
                    gdip.GdipDeleteGraphics(gfx)
                return w, h, self._extract_pargb(dst, w, h)
            finally:
                gdip.GdipDisposeImage(dst)
        finally:
            gdip.GdipDisposeImage(src)

    @staticmethod
    def _extract_pargb(bitmap, w: int, h: int) -> bytes:
        data = BITMAPDATA()
        rect = GDIRECT(0, 0, w, h)
        gdicheck(gdip.GdipBitmapLockBits(bitmap, C.byref(rect), 1, 0xE200B, C.byref(data)))
        try:
            row_bytes = w * 4
            if data.Stride == row_bytes:
                return C.string_at(data.Scan0, row_bytes * h)
            return b"".join(C.string_at(data.Scan0 + y * data.Stride, row_bytes) for y in range(h))
        finally:
            gdicheck(gdip.GdipBitmapUnlockBits(bitmap, C.byref(data)))

    def close(self):
        if self.token.value:
            gdip.GdiplusShutdown(self.token)
            self.token.value = 0


class Surface:
    """Top-down premultiplied 32-bit BGRA DIB section owning its GDI handles."""

    def __init__(self, width: int, height: int, pixels: bytes):
        self.width, self.height = width, height
        self.dc = checked(gdi.CreateCompatibleDC(None))
        self.bitmap = self.old = None
        self.bits = None
        try:
            info = BITMAPINFO(
                biSize=C.sizeof(BITMAPINFO), biWidth=width, biHeight=-height,
                biPlanes=1, biBitCount=32,
            )
            pointer = PTR()
            self.bitmap = checked(gdi.CreateDIBSection(self.dc, C.byref(info), 0, C.byref(pointer), None, 0))
            self.old = checked(gdi.SelectObject(self.dc, self.bitmap))
            self.bits = pointer.value
            C.memmove(pointer, pixels, len(pixels))
        except Exception:
            self.close()
            raise

    def display(self, hwnd, x: float, y: float, alpha: int = 255):
        level = max(0, min(255, int(alpha)))
        pos = W.POINT(round(x), round(y))
        size = W.SIZE(self.width, self.height)
        origin = W.POINT()
        blend = BLEND(0, 0, level, 1)
        checked(user.UpdateLayeredWindow(hwnd, None, C.byref(pos), C.byref(size), self.dc,
                                         C.byref(origin), 0, C.byref(blend), 2))

    def blit(self, target_dc, x: int = 0, y: int = 0):
        checked(gdi.BitBlt(target_dc, x, y, self.width, self.height, self.dc, 0, 0, 0x00CC0020))

    def close(self):
        if self.old:
            gdi.SelectObject(self.dc, self.old)
            self.old = None
        if self.bitmap:
            gdi.DeleteObject(self.bitmap)
            self.bitmap = None
        if self.dc:
            gdi.DeleteDC(self.dc)
            self.dc = None
        self.bits = None
