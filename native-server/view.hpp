#pragma once
#include "control.hpp"
#include <gdiplus.h>
#include <dwmapi.h>
#include <commdlg.h>
#include <windowsx.h>
#include <functional>
#include <cmath>

namespace vc {
using Color = int;
struct Palette {
    bool dark;
    Color bg = dark ? 0x101b26 : 0xf2f7fc;
    Color paper = dark ? 0x192836 : 0xffffff;
    Color ink = dark ? 0xeff6ff : 0x142e47;
    Color muted = dark ? 0xacbfd0 : 0x536b81;
    Color line = dark ? 0x324a5d : 0xdce8f1;
    Color accent = dark ? 0x67e8f2 : 0x00788a;
    Color tint = dark ? 0x164555 : 0xdff6f8;
    Color green = dark ? 0x60dfbc : 0x087957;
    Color red = dark ? 0xff8da4 : 0xb32e49;
    Color disabled = dark ? 0x273947 : 0xe7edf3;
    Color solidText = dark ? 0x092536 : 0xffffff;
    Color hover = dark ? 0x254b60 : 0xd6f2f7;
    Color hoverPrimary = dark ? 0x9ff6fc : 0x006476;
    Color nav = 0x10283d;
    Color active = 0x1b455c;
};
inline COLORREF rgb(Color c) { return RGB(c >> 16, (c >> 8) & 255, c & 255); }
inline Gdiplus::Color opaque(Color c) {return Gdiplus::Color(0xff000000u | c);}
inline bool systemDark() {
    DWORD light = 1, n = sizeof light;
    RegGetValueW(HKEY_CURRENT_USER, L"Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize",
                 L"AppsUseLightTheme", RRF_RT_REG_DWORD, nullptr, &light, &n);
    return !light;
}
inline HFONT font(int size, int weight, int language) {
    return CreateFontW(-size, 0, 0, 0, weight, FALSE, FALSE, FALSE, DEFAULT_CHARSET,
                       OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY,
                       DEFAULT_PITCH, language == 1 ? L"Yu Gothic UI" :
                       language == 0 ? L"Microsoft YaHei UI" : L"Segoe UI");
}
enum Style { Outline, Primary, Danger, Nav, Active, Soft };
struct Button {
    int id;
    Text label;
    int x, y, w, h;
    Style style;
    bool enabled;
};
struct Surface {
    HDC dc;
    int dpi, language;
    Palette p;
    int px(int unit) const { return MulDiv(unit, dpi, 96); }
    RECT bounds(int x, int y, int w, int h) const {
        return {px(x), px(y), px(x + w), px(y + h)};
    }
    void box(int x, int y, int w, int h, Color color, int radius = 0, Color line = 0) const {
        using namespace Gdiplus;
        auto rect = bounds(x, y, w, h);
        if (!radius) {
            auto brush = CreateSolidBrush(rgb(color));
            FillRect(dc, &rect, brush);
            DeleteObject(brush);
            return;
        }
        Graphics gfx(dc);
        gfx.SetSmoothingMode(SmoothingModeAntiAlias);
        GraphicsPath path;
        int d = px(2 * radius);
        path.AddArc(int(rect.left), int(rect.top), d, d, 180, 90);
        path.AddArc(int(rect.right) - d - 1, int(rect.top), d, d, 270, 90);
        path.AddArc(int(rect.right) - d - 1, int(rect.bottom) - d - 1, d, d, 0, 90);
        path.AddArc(int(rect.left), int(rect.bottom) - d - 1, d, d, 90, 90);
        path.CloseFigure();
        SolidBrush fill(opaque(color));
        gfx.FillPath(&fill, &path);
        if (line) {
            Pen pen(opaque(line), dpi / 96.f);
            gfx.DrawPath(&pen, &path);
        }
    }
    void label(int x, int y, int w, int h, const Text& s, Color color, int size = 15,
               int weight = 400, UINT format = DT_LEFT) const {
        RECT r = bounds(x, y, w, h);
        HFONT face = font(px(size), weight, language);
        auto old = SelectObject(dc, face);
        SetBkMode(dc, TRANSPARENT);
        SetTextColor(dc, rgb(color));
        DrawTextW(dc, s.c_str(), -1, &r, format | DT_NOPREFIX | DT_END_ELLIPSIS |
            ((format & DT_WORDBREAK) ? 0 : DT_VCENTER | DT_SINGLELINE));
        SelectObject(dc, old);
        DeleteObject(face);
    }
    void glyph(int x, int y, int index, Color color) const {
        using namespace Gdiplus;
        Graphics g(dc);
        g.SetSmoothingMode(SmoothingModeAntiAlias);
        float scale = dpi / 96.f;
        g.ScaleTransform(scale, scale);
        g.TranslateTransform(float(x), float(y));
        Pen pen(opaque(color), 1.7f);
        pen.SetLineCap(LineCapRound, LineCapRound, DashCapRound);
        switch (index) {
        case 0:
            for (int j : {2, 12}) {
                g.DrawRectangle(&pen, 1, j, 18, 6);
                g.DrawLine(&pen, 4, j + 3, 5, j + 3);
            }
            break;
        case 1:
            for (int i : {1, 12}) for (int j : {1, 12}) g.DrawRectangle(&pen, i, j, 7, 7);
            break;
        case 2:
            for (int j : {4, 10, 16}) {
                g.DrawLine(&pen, 2, j, 3, j);
                g.DrawLine(&pen, 7, j, 19, j);
            }
            break;
        case 3:
            for (int j : {4, 10, 16}) {
                int t = j == 10 ? 14 : 6;
                g.DrawLine(&pen, 1, j, t - 2, j);
                g.DrawEllipse(&pen, t - 2, j - 2, 4, 4);
                g.DrawLine(&pen, t + 2, j, 19, j);
            }
            break;
        case 4:
            g.DrawEllipse(&pen, 1, 1, 18, 18);
            g.DrawLine(&pen, 10, 9, 10, 14);
            g.DrawLine(&pen, 10, 5, 10, 6);
            break;
        default:
            for (int i = 0; i < 5; ++i) {
                int d = i == 2 ? 10 : (i % 2 ? 6 : 2);
                g.DrawLine(&pen, 5*i, 10-d, 5*i, 10+d);
            }
        }
    }
    void button(const Button& b, bool hot, bool down, bool focus) const {
        bool nav = b.style == Nav || b.style == Active;
        bool selected = b.style == Active;
        bool primary = b.style == Primary;
        bool soft = b.style == Soft || b.style == Danger;
        Color fill = !b.enabled ? p.disabled : nav ? (hot || selected ? p.active : p.nav)
            : primary ? (hot ? p.hoverPrimary : p.accent) : hot ? p.hover :
            soft ? (b.style == Danger ? (p.dark ? 0x462939 : 0xffeff3) : p.tint) : p.paper;
        Color ink = !b.enabled ? p.muted : nav ? (selected ? 0x7ceaf2 : 0xd4e5f4)
            : primary ? p.solidText : b.style == Danger ? p.red : soft ? p.accent : p.ink;
        box(b.x, b.y, b.w, b.h, nav ? p.nav : p.paper);
        box(b.x + 1, b.y + 1, b.w - 2, b.h - 2, fill, 9, focus ? ink :
            (b.style == Outline && b.enabled ? p.line : 0));
        if (nav) glyph(b.x + 14, b.y + (b.h - 20) / 2, b.id - 1, ink);
        int l = nav ? 46 : 5;
        label(b.x + l, b.y + (down ? 1 : 0), b.w - l - 5, b.h, b.label, ink,
              nav ? 16 : 14, selected || primary ? 600 : 500, nav ? DT_LEFT : DT_CENTER);
    }
};
inline Text pick(HWND window, const wchar_t* filter, bool save = false) {
    wchar_t file[32768]{};
    OPENFILENAMEW dialog{};
    dialog.lStructSize = sizeof dialog;
    dialog.hwndOwner = window;
    dialog.lpstrFile = file;
    dialog.nMaxFile = DWORD(std::size(file));
    dialog.lpstrFilter = filter;
    dialog.Flags = OFN_NOCHANGEDIR | OFN_PATHMUSTEXIST | OFN_EXPLORER |
                   (save ? OFN_OVERWRITEPROMPT : OFN_FILEMUSTEXIST);
    if (save) dialog.lpstrDefExt = L"zip";
    return (save ? GetSaveFileNameW(&dialog) : GetOpenFileNameW(&dialog)) ? file : L"";
}
inline Text content(HWND edit) {
    int n = GetWindowTextLengthW(edit);
    Text text(n + 1, 0);
    text.resize(GetWindowTextW(edit, text.data(), n + 1));
    return text;
}
inline void change(HWND edit, const Text& text) {
    if (content(edit) != text) SetWindowTextW(edit, text.c_str());
}
inline int portOf(const Text& str) {
    if (str.empty() || str.size() > 5 || str.find_first_not_of(L"0123456789") != Text::npos) return 0;
    int value = std::stoi(str);
    return value <= 65535 ? value : 0;
}
} // namespace vc
