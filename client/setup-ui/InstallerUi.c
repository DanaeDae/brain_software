/* NSIS 3.04 Unicode uses a 32-bit installer stub for x64 packages.
 * Rebuild from the repository root with the pinned Zig compiler:
 * uv tool run --from ziglang==0.15.2 python-zig cc -target x86-windows-gnu -shared -Os -s client/setup-ui/InstallerUi.c -o client/setup-ui/InstallerUi.dll -lcomctl32 -luxtheme -ldwmapi -lgdi32 -luser32
 */
#define UNICODE
#define _UNICODE
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#endif
#include <windows.h>
#include <windowsx.h>
#include <commctrl.h>
#include <dwmapi.h>
#include <uxtheme.h>
#include <string.h>
#include <wchar.h>

#define BRAND RGB(42, 110, 233)
#define BRAND_HOVER RGB(51, 112, 255)
#define BRAND_PRESSED RGB(27, 77, 255)
#define TITLE_BG RGB(69, 75, 90)
#define WHITE RGB(255, 255, 255)
#define EDIT_BG RGB(247, 248, 250)
#define CONTROL_TEXT RGB(52, 61, 76)
#define BORDER RGB(224, 225, 229)
#define CLOSE_ID 9210

enum { PRIMARY = 1, SECONDARY, CHECKBOX, CLOSE_BUTTON };
enum { FRAME_SUBCLASS = 1, TITLE_SUBCLASS, BUTTON_SUBCLASS, EDIT_SUBCLASS, BOX_SUBCLASS, PROGRESS_SUBCLASS };
enum {
    PROGRESS_TIMER = 9211,
    PROGRESS_TICK_MS = 50,
    PROGRESS_REPORTED_LIMIT = 70,
    PROGRESS_FILE_LIMIT = 92,
    PROGRESS_FINALIZING = 94,
    PROGRESS_PENDING_LIMIT = 98,
    PROGRESS_ESTIMATE_LEAD = 22,
    WM_PROGRESS_FINALIZING = WM_APP + 1,
    WM_PROGRESS_FINISHED = WM_APP + 2,
};

typedef struct NsisStack {
    struct NsisStack *next;
    WCHAR text[1];
} NsisStack;

static int dpi = 96;
static HWND closeButton;
static BOOL finishPage;
static HWND finishAction;
static HFONT titleFont;
static struct {
    HWND label;
    int percent;
    int reported;
    int ceiling;
    BOOL timerActive;
    ULONGLONG lastStep;
} progress;

static NsisStack *Pop(NsisStack **stack)
{
    NsisStack *item = *stack;
    if (item) *stack = item->next;
    return item;
}

static UINT_PTR PopNumber(NsisStack **stack)
{
    NsisStack *item = Pop(stack);
    if (!item) return 0;
    UINT_PTR number = (UINT_PTR)wcstoul(item->text, NULL, 0);
    GlobalFree(item);
    return number;
}

static void PushText(NsisStack **stack, int capacity, const WCHAR *text)
{
    NsisStack *item = GlobalAlloc(GPTR, FIELD_OFFSET(NsisStack, text) + capacity * sizeof(WCHAR));
    if (!item) return;
    lstrcpynW(item->text, text, capacity);
    item->next = *stack;
    *stack = item;
}

typedef struct VersionPart {
    const WCHAR *text;
    size_t length;
    BOOL numeric;
} VersionPart;

typedef struct ReleaseVersion {
    VersionPart core[3];
    const WCHAR *prerelease;
} ReleaseVersion;

static VersionPart ReadVersionPart(const WCHAR **cursor)
{
    VersionPart part = {*cursor, 0, TRUE};
    for (;;) {
        const WCHAR c = **cursor;
        if (c < L'0' || c > L'9') {
            if (!(c >= L'A' && c <= L'Z') && !(c >= L'a' && c <= L'z') && c != L'-') break;
            part.numeric = FALSE;
        }
        ++*cursor;
        ++part.length;
    }
    return part;
}

static BOOL ParseVersion(const WCHAR *text, ReleaseVersion *version)
{
    for (int i = 0; i < 3; ++i) {
        const WCHAR *start = text;
        while (*text >= L'0' && *text <= L'9') ++text;
        VersionPart part = {start, (size_t)(text - start), TRUE};
        if (!part.length || (part.length > 1 && part.text[0] == L'0')) return FALSE;
        version->core[i] = part;
        if (i < 2 && *text++ != L'.') return FALSE;
    }
    version->prerelease = NULL;
    if (*text == L'-') {
        version->prerelease = ++text;
        for (;;) {
            VersionPart part = ReadVersionPart(&text);
            if (!part.length || (part.numeric && part.length > 1 && part.text[0] == L'0')) return FALSE;
            if (*text != L'.') break;
            ++text;
        }
    }
    if (*text == L'+') {
        do {
            ++text;
            if (!ReadVersionPart(&text).length) return FALSE;
        } while (*text == L'.');
    }
    return *text == L'\0';
}

static int CompareVersionParts(VersionPart a, VersionPart b)
{
    if (a.numeric != b.numeric) return a.numeric ? -1 : 1;
    if (a.numeric && a.length != b.length) return a.length < b.length ? -1 : 1;
    const int order = wmemcmp(a.text, b.text, min(a.length, b.length));
    if (order) return order < 0 ? -1 : 1;
    return a.length == b.length ? 0 : a.length < b.length ? -1 : 1;
}

static int CompareReleaseVersions(const ReleaseVersion *a, const ReleaseVersion *b)
{
    for (int i = 0; i < 3; ++i) {
        const int order = CompareVersionParts(a->core[i], b->core[i]);
        if (order) return order;
    }
    const WCHAR *left = a->prerelease, *right = b->prerelease;
    if (!left || !right) return !left && !right ? 0 : left ? -1 : 1;
    for (;;) {
        VersionPart leftPart = ReadVersionPart(&left);
        VersionPart rightPart = ReadVersionPart(&right);
        const int order = CompareVersionParts(leftPart, rightPart);
        if (order) return order;
        if (*left != L'.' || *right != L'.') return *left == L'.' ? 1 : *right == L'.' ? -1 : 0;
        ++left;
        ++right;
    }
}

static const char *SkipJsonWhitespace(const char *cursor)
{
    while (*cursor == ' ' || *cursor == '\n' || *cursor == '\r' || *cursor == '\t') ++cursor;
    return cursor;
}

static const char *JsonStringEnd(const char *cursor)
{
    for (; *cursor; ++cursor) {
        if (*cursor == '"') return cursor;
        if (*cursor == '\\' && cursor[1]) ++cursor;
    }
    return NULL;
}

// Older installers stored the product specification only in the bundled manifest.
static void ReadManifestSpecification(const char *json, WCHAR *spec, size_t capacity)
{
    const char *cursor = SkipJsonWhitespace(json);
    if (*cursor++ != '{') return;
    unsigned depth = 1;
    BOOL hasVersion = FALSE;
    for (; *cursor && depth; ++cursor) {
        if (*cursor == '{' || *cursor == '[') ++depth;
        else if (*cursor == '}' || *cursor == ']') --depth;
        else if (*cursor == '"') {
            const char *word = cursor + 1;
            cursor = JsonStringEnd(word);
            if (!cursor) return;
            const char *separator = SkipJsonWhitespace(cursor + 1);
            if (depth != 1 || *separator != ':') continue;
            size_t length = (size_t)(cursor - word);
            if (length == sizeof("product_version") - 1 && !memcmp(word, "product_version", length)) hasVersion = TRUE;
            if (length != sizeof("product_spec") - 1 || memcmp(word, "product_spec", length)) continue;
            const char *value = SkipJsonWhitespace(separator + 1);
            if (*value++ != '"') return;
            const char *end = JsonStringEnd(value);
            if (!end || end == value || (size_t)(end - value) >= capacity) return;
            for (const char *p = value; p < end; ++p) {
                if (!((*p >= 'A' && *p <= 'Z') || (*p >= 'a' && *p <= 'z') ||
                      (*p >= '0' && *p <= '9') || *p == '-')) return;
            }
            for (size_t i = 0; i < (size_t)(end - value); ++i) spec[i] = (WCHAR)value[i];
            return;
        }
    }
    if (!depth && hasVersion) lstrcpynW(spec, L"full", (int)capacity);
}

static int Scale(int pixels)
{
    return MulDiv(pixels, dpi, 96);
}

static void Fill(HDC dc, RECT rect, COLORREF color)
{
    HBRUSH brush = CreateSolidBrush(color);
    FillRect(dc, &rect, brush);
    DeleteObject(brush);
}

static void Rounded(HDC dc, RECT rect, int radius, COLORREF background, COLORREF border)
{
    HBRUSH brush = CreateSolidBrush(background);
    HPEN pen = CreatePen(PS_SOLID, 1, border);
    HGDIOBJ oldBrush = SelectObject(dc, brush);
    HGDIOBJ oldPen = SelectObject(dc, pen);
    RoundRect(dc, rect.left, rect.top, rect.right, rect.bottom, radius * 2, radius * 2);
    SelectObject(dc, oldPen);
    SelectObject(dc, oldBrush);
    DeleteObject(pen);
    DeleteObject(brush);
}

static void DrawLabel(HWND window, HDC dc, RECT bounds, COLORREF color, UINT align)
{
    WCHAR text[256];
    GetWindowTextW(window, text, ARRAYSIZE(text));
    HGDIOBJ oldFont = SelectObject(dc, (HFONT)SendMessageW(window, WM_GETFONT, 0, 0));
    SetBkMode(dc, TRANSPARENT);
    SetTextColor(dc, color);
    DrawTextW(dc, text, -1, &bounds, align | DT_SINGLELINE | DT_VCENTER | DT_HIDEPREFIX);
    if (oldFont) SelectObject(dc, oldFont);
}

static BOOL Hot(HWND window)
{
    POINT cursor;
    return GetCursorPos(&cursor) && WindowFromPoint(cursor) == window;
}

static void DrawCheck(HWND window, HDC dc, RECT bounds, BOOL hot)
{
    const BOOL checked = SendMessageW(window, BM_GETCHECK, 0, 0) == BST_CHECKED;
    const int size = Scale(21);
    const int y = (bounds.bottom - size) / 2;
    RECT box = {0, y, size, y + size};
    const COLORREF blue = hot ? BRAND_HOVER : RGB(45, 112, 232);
    Rounded(dc, box, Scale(2), checked ? blue : WHITE, checked || hot ? blue : RGB(190, 200, 216));
    if (checked) {
        HPEN pen = CreatePen(PS_SOLID, Scale(2), WHITE);
        HGDIOBJ oldPen = SelectObject(dc, pen);
        POINT check[] = {{Scale(5), y + Scale(11)}, {Scale(9), y + Scale(15)}, {Scale(16), y + Scale(7)}};
        Polyline(dc, check, ARRAYSIZE(check));
        SelectObject(dc, oldPen);
        DeleteObject(pen);
    }
    bounds.left = Scale(30);
    DrawLabel(window, dc, bounds, CONTROL_TEXT, DT_LEFT);
}

static void PaintButton(HWND window, DWORD_PTR kind)
{
    PAINTSTRUCT paint;
    RECT bounds;
    HDC dc = BeginPaint(window, &paint);
    GetClientRect(window, &bounds);
    BOOL enabled = IsWindowEnabled(window);
    BOOL hot = enabled && Hot(window);
    BOOL pressed = enabled && (SendMessageW(window, BM_GETSTATE, 0, 0) & BST_PUSHED);
    Fill(dc, bounds, kind == CLOSE_BUTTON ? TITLE_BG : WHITE);
    if (kind == CHECKBOX) {
        DrawCheck(window, dc, bounds, hot);
    } else if (kind == CLOSE_BUTTON) {
        if (hot) Rounded(dc, bounds, Scale(4), RGB(91, 98, 114), RGB(91, 98, 114));
        int x = bounds.right / 2, y = bounds.bottom / 2, half = Scale(5);
        HPEN pen = CreatePen(PS_SOLID, Scale(2), enabled ? WHITE : RGB(169, 176, 184));
        HGDIOBJ oldPen = SelectObject(dc, pen);
        MoveToEx(dc, x - half, y - half, NULL);
        LineTo(dc, x + half + 1, y + half + 1);
        MoveToEx(dc, x + half, y - half, NULL);
        LineTo(dc, x - half - 1, y + half + 1);
        SelectObject(dc, oldPen);
        DeleteObject(pen);
    } else {
        const BOOL primary = kind == PRIMARY;
        COLORREF background = WHITE, border = BORDER, text = CONTROL_TEXT;
        if (primary) {
            background = !enabled ? RGB(148, 179, 242) : pressed ? BRAND_PRESSED : hot ? BRAND_HOVER : BRAND;
            border = background;
            text = WHITE;
        } else if (!enabled) {
            text = RGB(169, 176, 184);
        } else if (pressed || hot) {
            background = pressed ? RGB(237, 240, 245) : RGB(242, 245, 255);
        }
        Rounded(dc, bounds, Scale(10), background, border);
        DrawLabel(window, dc, bounds, text, DT_CENTER);
    }
    if (GetFocus() == window && !(SendMessageW(window, WM_QUERYUISTATE, 0, 0) & UISF_HIDEFOCUS)) {
        InflateRect(&bounds, -Scale(3), -Scale(3));
        DrawFocusRect(dc, &bounds);
    }
    EndPaint(window, &paint);
}

static LRESULT CALLBACK ButtonProc(HWND window, UINT message, WPARAM wparam, LPARAM lparam,
                                    UINT_PTR subclass, DWORD_PTR kind)
{
    if (message == WM_PAINT) {
        PaintButton(window, kind);
        return 0;
    }
    if (message == WM_ERASEBKGND) return 1;
    if (message == WM_NCDESTROY) RemoveWindowSubclass(window, ButtonProc, subclass);
    LRESULT result = DefSubclassProc(window, message, wparam, lparam);
    switch (message) {
    case WM_MOUSEMOVE: {
        TRACKMOUSEEVENT tracking = {sizeof(tracking), TME_LEAVE, window, 0};
        TrackMouseEvent(&tracking);
        /* fall through */
    }
    case WM_MOUSELEAVE:
    case WM_ENABLE:
    case WM_SETTEXT:
    case WM_SETFOCUS:
    case WM_KILLFOCUS:
    case WM_UPDATEUISTATE:
    case BM_SETSTATE:
    case BM_SETCHECK:
        InvalidateRect(window, NULL, FALSE);
    }
    return result;
}

static void StyleButton(HWND window, DWORD_PTR kind)
{
    if (!window) return;
    SetWindowSubclass(window, ButtonProc, BUTTON_SUBCLASS, kind);
    InvalidateRect(window, NULL, FALSE);
}

static LRESULT CALLBACK TitleProc(HWND window, UINT message, WPARAM wparam, LPARAM lparam,
                                  UINT_PTR subclass, DWORD_PTR data)
{
    if (message == WM_NCHITTEST) return HTTRANSPARENT;
    if (message == WM_PAINT) {
        RECT bounds;
        PAINTSTRUCT paint;
        HDC dc = BeginPaint(window, &paint);
        GetClientRect(window, &bounds);
        Fill(dc, bounds, TITLE_BG);
        bounds.left = Scale(24);
        DrawLabel(window, dc, bounds, WHITE, DT_LEFT);
        EndPaint(window, &paint);
        return 0;
    }
    if (message == WM_NCDESTROY) RemoveWindowSubclass(window, TitleProc, subclass);
    return DefSubclassProc(window, message, wparam, lparam);
}

static LRESULT CALLBACK FrameProc(HWND window, UINT message, WPARAM wparam, LPARAM lparam,
                                  UINT_PTR subclass, DWORD_PTR data)
{
    switch (message) {
    case WM_NCHITTEST: {
        POINT point = {GET_X_LPARAM(lparam), GET_Y_LPARAM(lparam)};
        RECT close;
        if (GetWindowRect(closeButton, &close) && PtInRect(&close, point)) return HTCLIENT;
        ScreenToClient(window, &point);
        if (point.y >= 0 && point.y < Scale(52)) return HTCAPTION;
        break;
    }
    case WM_COMMAND:
        if (LOWORD(wparam) == CLOSE_ID && HIWORD(wparam) == BN_CLICKED && IsWindowEnabled(closeButton)) {
            PostMessageW(window, WM_CLOSE, 0, 0);
            return 0;
        }
        break;
    case WM_CLOSE:
        if (!IsWindowEnabled(closeButton)) return 0;
        if (finishPage) {
            // Closing the wizard skips the optional launch or restart.
            if (finishAction) SendMessageW(finishAction, BM_SETCHECK, BST_UNCHECKED, 0);
            PostMessageW(window, WM_COMMAND, IDOK, 0);
        } else {
            PostMessageW(window, WM_COMMAND, IDCANCEL, 0);
        }
        return 0;
    case WM_NCDESTROY:
        RemoveWindowSubclass(window, FrameProc, subclass);
        DeleteObject(titleFont);
        closeButton = NULL;
        titleFont = NULL;
        break;
    }
    return DefSubclassProc(window, message, wparam, lparam);
}

static LRESULT CALLBACK BoxProc(HWND window, UINT message, WPARAM wparam, LPARAM lparam,
                                UINT_PTR subclass, DWORD_PTR data)
{
    HWND edit = (HWND)data;
    if (message == WM_LBUTTONDOWN) {
        SetFocus(edit);
        return 0;
    }
    if (message == WM_PAINT) {
        RECT bounds;
        PAINTSTRUCT paint;
        HDC dc = BeginPaint(window, &paint);
        GetClientRect(window, &bounds);
        Fill(dc, bounds, WHITE);
        Rounded(dc, bounds, Scale(11), EDIT_BG, GetFocus() == edit ? BRAND : RGB(190, 200, 216));
        EndPaint(window, &paint);
        return 0;
    }
    if (message == WM_NCDESTROY) RemoveWindowSubclass(window, BoxProc, subclass);
    return DefSubclassProc(window, message, wparam, lparam);
}

static LRESULT CALLBACK EditProc(HWND window, UINT message, WPARAM wparam, LPARAM lparam,
                                 UINT_PTR subclass, DWORD_PTR data)
{
    if (message == WM_NCDESTROY) RemoveWindowSubclass(window, EditProc, subclass);
    LRESULT result = DefSubclassProc(window, message, wparam, lparam);
    if (message == WM_SETFOCUS || message == WM_KILLFOCUS) InvalidateRect((HWND)data, NULL, FALSE);
    return result;
}

static void RenderProgress(HWND window, int percent)
{
    if (percent <= progress.percent) return;
    progress.percent = percent;
    WCHAR text[8];
    wsprintfW(text, L"%d%%", percent);
    SetWindowTextW(progress.label, text);
    InvalidateRect(window, NULL, FALSE);
}

static void AdvanceProgress(HWND window, ULONGLONG now)
{
    if (!progress.timerActive) return;
    // The archive and the NSIS instruction counter report into the same native bar.
    // Reserve room for the silent file copy, and ease increasingly slowly ahead of reports.
    const int ceiling = min(progress.ceiling, progress.reported + PROGRESS_ESTIMATE_LEAD);
    if (progress.percent >= ceiling) return;
    const int lead = max(0, progress.percent - progress.reported);
    const unsigned delay = progress.percent < progress.reported ? PROGRESS_TICK_MS
                                                                : 600 + 8 * lead * lead;
    if (now - progress.lastStep < delay) return;
    progress.lastStep = now;
    RenderProgress(window, progress.percent + 1);
}

static void StopProgressTimer(HWND window)
{
    if (progress.timerActive) KillTimer(window, PROGRESS_TIMER);
    progress.timerActive = FALSE;
}

static LRESULT CALLBACK ProgressProc(HWND window, UINT message, WPARAM wparam, LPARAM lparam,
                                     UINT_PTR subclass, DWORD_PTR data)
{
    if (message == WM_TIMER && wparam == PROGRESS_TIMER) {
        AdvanceProgress(window, GetTickCount64());
        return 0;
    }
    if (message == WM_PROGRESS_FINALIZING) {
        progress.reported = PROGRESS_FINALIZING;
        progress.ceiling = PROGRESS_PENDING_LIMIT;
        if (!progress.timerActive) RenderProgress(window, progress.reported);
        return 0;
    }
    if (message == WM_PROGRESS_FINISHED) {
        StopProgressTimer(window);
        progress.ceiling = 0;
        if (wparam) RenderProgress(window, 100);
        return 0;
    }
    if (message == WM_ERASEBKGND) return 1;
    if (message == WM_PAINT) {
        RECT bounds;
        PAINTSTRUCT paint;
        HDC dc = BeginPaint(window, &paint);
        GetClientRect(window, &bounds);
        Fill(dc, bounds, WHITE);
        const int radius = bounds.bottom / 2;
        const COLORREF track = RGB(232, 236, 244);
        Rounded(dc, bounds, radius, track, track);
        if (progress.percent > 0) {
            bounds.right = MulDiv(bounds.right, progress.percent, 100);
            Rounded(dc, bounds, min(radius, bounds.right / 2), BRAND, BRAND);
        }
        EndPaint(window, &paint);
        return 0;
    }
    if (message == WM_NCDESTROY) {
        StopProgressTimer(window);
        RemoveWindowSubclass(window, ProgressProc, subclass);
    }
    LRESULT result = DefSubclassProc(window, message, wparam, lparam);
    if (progress.ceiling == PROGRESS_FILE_LIMIT &&
        (message == PBM_SETPOS || message == PBM_DELTAPOS || message == PBM_STEPIT)) {
        const int low = (int)SendMessageW(window, PBM_GETRANGE, TRUE, 0);
        const int high = (int)SendMessageW(window, PBM_GETRANGE, FALSE, 0);
        const int position = (int)SendMessageW(window, PBM_GETPOS, 0, 0);
        if (high > low) {
            const int reported = MulDiv(position - low, PROGRESS_REPORTED_LIMIT, high - low);
            progress.reported = max(progress.reported, min(reported, PROGRESS_REPORTED_LIMIT));
            if (!progress.timerActive) RenderProgress(window, progress.reported);
        }
    }
    return result;
}

#define NSIS_EXPORT(name) __declspec(dllexport) void __cdecl name(HWND parent, int stringSize, WCHAR *vars, NsisStack **stack, void *extra)

NSIS_EXPORT(CompareVersions)
{
    NsisStack *left = Pop(stack), *right = Pop(stack);
    ReleaseVersion a, b;
    const WCHAR *result = L"invalid";
    if (left && right && ParseVersion(left->text, &a) && ParseVersion(right->text, &b)) {
        const int order = CompareReleaseVersions(&a, &b);
        result = order < 0 ? L"-1" : order > 0 ? L"1" : L"0";
    }
    if (left) GlobalFree(left);
    if (right) GlobalFree(right);
    PushText(stack, stringSize, result);
}

NSIS_EXPORT(ReadInstalledSpecification)
{
    WCHAR spec[64] = L"";
    NsisStack *file = Pop(stack);
    HANDLE handle = file ? CreateFileW(file->text, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING,
                                       FILE_ATTRIBUTE_NORMAL, NULL) : INVALID_HANDLE_VALUE;
    if (handle != INVALID_HANDLE_VALUE) {
        const DWORD size = GetFileSize(handle, NULL);
        if (size > 0 && size <= 1024 * 1024) {
            char *json = GlobalAlloc(GPTR, size + 1);
            DWORD read;
            if (json && ReadFile(handle, json, size, &read, NULL) && read == size) {
                ReadManifestSpecification(json, spec, ARRAYSIZE(spec));
            }
            if (json) GlobalFree(json);
        }
        CloseHandle(handle);
    }
    if (file) GlobalFree(file);
    PushText(stack, stringSize, spec);
}

NSIS_EXPORT(Initialize)
{
    dpi = (int)PopNumber(stack);
    const int style = GetWindowLongW(parent, GWL_STYLE);
    SetWindowLongW(parent, GWL_STYLE, style & ~(WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX));
    SetWindowPos(parent, NULL, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED);
    const int cornerPreference = 2;
    DwmSetWindowAttribute(parent, 33, &cornerPreference, sizeof(cornerPreference));
    SetWindowSubclass(parent, FrameProc, FRAME_SUBCLASS, 0);

    WCHAR name[128];
    GetWindowTextW(parent, name, ARRAYSIZE(name));
    titleFont = CreateFontW(-Scale(17), 0, 0, 0, FW_BOLD, FALSE, FALSE, FALSE, DEFAULT_CHARSET,
                            OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY, DEFAULT_PITCH, L"Microsoft YaHei UI");
    HWND title = CreateWindowExW(0, L"STATIC", name, WS_CHILD | WS_VISIBLE,
                                0, 0, Scale(840), Scale(52), parent, NULL, NULL, NULL);
    SendMessageW(title, WM_SETFONT, (WPARAM)titleFont, TRUE);
    SetWindowSubclass(title, TitleProc, TITLE_SUBCLASS, 0);
    NsisStack *closeText = Pop(stack);
    closeButton = CreateWindowExW(0, L"BUTTON", closeText ? closeText->text : L"Close", WS_CHILD | WS_VISIBLE | WS_TABSTOP,
                                 Scale(796), Scale(10), Scale(36), Scale(32), parent,
                                 (HMENU)CLOSE_ID, NULL, NULL);
    if (closeText) GlobalFree(closeText);
    StyleButton(closeButton, CLOSE_BUTTON);
}

NSIS_EXPORT(Button)
{
    HWND button = (HWND)PopNumber(stack);
    StyleButton(button, PopNumber(stack));
}

NSIS_EXPORT(AllowClose)
{
    EnableWindow(closeButton, (BOOL)PopNumber(stack));
}

NSIS_EXPORT(Finish)
{
    finishPage = TRUE;
    finishAction = (HWND)PopNumber(stack);
}

NSIS_EXPORT(Edit)
{
    HWND edit = (HWND)PopNumber(stack);
    if (!edit) return;
    HWND page = GetParent(edit);
    RECT bounds;
    GetWindowRect(edit, &bounds);
    MapWindowPoints(NULL, page, (POINT *)&bounds, 2);
    const int width = bounds.right - bounds.left, height = bounds.bottom - bounds.top;
    HWND box = CreateWindowExW(0, L"STATIC", L"", WS_CHILD | WS_VISIBLE | WS_CLIPSIBLINGS,
                              bounds.left, bounds.top, width, height, page, NULL, NULL, NULL);
    if (!box) return;
    SetWindowSubclass(box, BoxProc, BOX_SUBCLASS, (DWORD_PTR)edit);
    SetWindowSubclass(edit, EditProc, EDIT_SUBCLASS, (DWORD_PTR)box);
    SetWindowPos(box, edit, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
    SetWindowTheme(edit, L"", L"");
    SetWindowLongW(edit, GWL_STYLE, (GetWindowLongW(edit, GWL_STYLE) & ~WS_BORDER) | WS_CLIPSIBLINGS);
    SetWindowLongW(edit, GWL_EXSTYLE, GetWindowLongW(edit, GWL_EXSTYLE) & ~WS_EX_CLIENTEDGE);
    HDC dc = GetDC(edit);
    HFONT font = (HFONT)SendMessageW(edit, WM_GETFONT, 0, 0);
    HGDIOBJ oldFont = SelectObject(dc, font);
    TEXTMETRICW metrics;
    int line = GetTextMetricsW(dc, &metrics) ? metrics.tmHeight : Scale(22);
    if (oldFont) SelectObject(dc, oldFont);
    ReleaseDC(edit, dc);
    const int inset = Scale(14);
    SetWindowPos(edit, NULL, bounds.left + inset, bounds.top + (height - line) / 2,
                 width - inset * 2, line, SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED);
    SendMessageW(edit, EM_SETMARGINS, EC_LEFTMARGIN | EC_RIGHTMARGIN,
                 MAKELPARAM(EC_USEFONTINFO, EC_USEFONTINFO));
    PostMessageW(edit, EM_SETSEL, 0, 0);
}

NSIS_EXPORT(Progress)
{
    HWND bar = (HWND)PopNumber(stack);
    HWND label = (HWND)PopNumber(stack);
    if (!bar || !label || !SetWindowSubclass(bar, ProgressProc, PROGRESS_SUBCLASS, 0)) return;
    ZeroMemory(&progress, sizeof(progress));
    progress.label = label;
    progress.ceiling = PROGRESS_FILE_LIMIT;
    progress.lastStep = GetTickCount64();
    progress.timerActive = SetTimer(bar, PROGRESS_TIMER, PROGRESS_TICK_MS, NULL) != 0;
    InvalidateRect(bar, NULL, FALSE);
}

NSIS_EXPORT(Finalizing)
{
    HWND bar = (HWND)PopNumber(stack);
    if (bar) SendMessageW(bar, WM_PROGRESS_FINALIZING, 0, 0);
}

NSIS_EXPORT(Complete)
{
    HWND bar = (HWND)PopNumber(stack);
    const UINT_PTR succeeded = PopNumber(stack);
    if (bar) SendMessageW(bar, WM_PROGRESS_FINISHED, succeeded, 0);
}
