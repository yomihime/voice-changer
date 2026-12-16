#pragma once
#include "control.hpp"
#include <gdiplus.h>
#include <dwmapi.h>
#include <commdlg.h>
#include <windowsx.h>
#include <commctrl.h>
#include <functional>
#include <cmath>

namespace vc {
using Color = int;
// Cherry, grape, mint, sky and honey. Stored indices are shared by light and dark modes.
struct Accent {
    int base, light, wash, shade, hover, nightHover, strong, soft, nav, active, background;
};
inline constexpr Accent accents[]{
    {0xbf326b,0xffa6ca,0xffe7f0,0x562940,0xffd9e9,0x66344d,0xa72457,0xffc5df,0x36223b,0x603454,0xfff6fa},
    {0x7643be,0xd3b5ff,0xefe6ff,0x433061,0xe6d8ff,0x513a72,0x6032a1,0xe5ceff,0x28213f,0x4d3873,0xf8f6ff},
    {0x007662,0x71e7cc,0xdbf8ee,0x164840,0xcbf1e7,0x20564e,0x006052,0xa5f8e3,0x103436,0x20554e,0xf2fbf8},
    {0x126eae,0x8fd6ff,0xe0f2ff,0x193f5d,0xd0ebff,0x24506b,0x115d90,0xb7eaff,0x142b44,0x244c70,0xf2f8ff},
    {0x875400,0xffda64,0xffefb4,0x51401a,0xffe48b,0x665021,0x6e4300,0xffe99a,0x392c20,0x655026,0xfffbee}
};
inline constexpr int accentCount=int(sizeof(accents)/sizeof(accents[0]));
inline int accentIndex=0;
struct Palette {
    bool dark;
    Accent tone=accents[accentIndex];
    Color bg = dark ? 0x151824 : tone.background;
    Color paper = dark ? 0x192836 : 0xffffff;
    Color ink = dark ? 0xeff6ff : 0x142e47;
    Color muted = dark ? 0xacbfd0 : 0x536b81;
    Color line = dark ? 0x324a5d : 0xdce8f1;
    Color accent = dark ? tone.light : tone.base;
    Color tint = dark ? tone.shade : tone.wash;
    Color green = dark ? 0x60dfbc : 0x087957;
    Color red = dark ? 0xff8da4 : 0xb32e49;
    Color disabled = dark ? 0x273947 : 0xe7edf3;
    Color solidText = dark ? 0x092536 : 0xffffff;
    Color hover = dark ? tone.nightHover : tone.hover;
    Color hoverPrimary = dark ? tone.soft : tone.strong;
    Color nav = tone.nav;
    Color active = tone.active;
};
inline COLORREF rgb(Color c) { return RGB(c >> 16, (c >> 8) & 255, c & 255); }
inline int fitDpi(int dpi,const RECT& work) {
    // Preserve the complete 900 x 600 layout when desktop scaling leaves less usable space.
    int fit=std::min((work.right-work.left)*96/900,(work.bottom-work.top)*96/600);
    return fit>0 ? std::min(fit,dpi) : dpi;
}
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
enum Style { Outline, Primary, Danger, Nav, Active, Soft, HeaderAction, ToggleOn, ToggleOff,
             CaptionMin, CaptionMax, CaptionClose,
             CaptionRestore, Selector, Choice, ChoiceOn, Check, CheckOn, DialogClose,
             MenuEntry, MenuCurrent, TrayEntry, TrayCurrent, TrayExit, SwatchCherry, SwatchGrape, SwatchMint, SwatchSky, SwatchHoney };
static_assert(SwatchHoney-SwatchCherry+1==accentCount);
struct Button {
    int id;
    Text label;
    int x, y, w, h;
    Style style;
    bool enabled;
    Text sessionId{};
    Text accessiblePrefix{};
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
        const int width = rect.right - rect.left - 1, height = rect.bottom - rect.top - 1;
        if (width <= 0 || height <= 0) return;
        if (w == h && 2 * radius >= w) {
            path.AddEllipse(int(rect.left), int(rect.top), width, height);
        } else {
            const int d = (std::min)(px(2 * radius), (std::min)(width, height));
            path.AddArc(int(rect.left), int(rect.top), d, d, 180, 90);
            path.AddArc(int(rect.right) - d - 1, int(rect.top), d, d, 270, 90);
            path.AddArc(int(rect.right) - d - 1, int(rect.bottom) - d - 1, d, d, 0, 90);
            path.AddArc(int(rect.left), int(rect.bottom) - d - 1, d, d, 90, 90);
            path.CloseFigure();
        }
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
        case 5:
            g.DrawRectangle(&pen,6,1,8,6);
            g.DrawLine(&pen,10,7,10,10);
            g.DrawLine(&pen,4,10,16,10);
            for (int j : {4,16}) {
                g.DrawLine(&pen,j,10,j,13);
                g.DrawRectangle(&pen,j-3,13,6,5);
            }
            break;
        case 4:
            g.DrawEllipse(&pen, 1, 1, 18, 18);
            g.DrawLine(&pen, 10, 9, 10, 14);
            g.DrawLine(&pen, 10, 5, 10, 6);
            break;
        case 7:
            g.DrawRectangle(&pen,3,3,14,14);
            g.DrawRectangle(&pen,7,7,6,6);
            for (int j : {6,10,14}) {
                g.DrawLine(&pen,j,0,j,3);
                g.DrawLine(&pen,j,17,j,20);
                g.DrawLine(&pen,0,j,3,j);
                g.DrawLine(&pen,17,j,20,j);
            }
            break;
        default:
            for (int i = 0; i < 5; ++i) {
                int d = i == 2 ? 10 : (i % 2 ? 6 : 2);
                g.DrawLine(&pen, 5*i, 10-d, 5*i, 10+d);
            }
        }
    }
    void button(const Button& b, bool hot, bool down, bool focus, const RECT* pixels=nullptr) const {
        // A child width rounded from both edges can differ by a pixel from px(b.w).
        auto background = [&](Color color) {
            if (!pixels) { box(b.x,b.y,b.w,b.h,color); return; }
            auto brush=CreateSolidBrush(rgb(color));
            FillRect(dc,pixels,brush);
            DeleteObject(brush);
        };
        if (b.style>=SwatchCherry && b.style<=SwatchHoney) {
            int index=b.style-SwatchCherry;
            bool selected=index==accentIndex;
            auto tone=accents[index];
            background(p.paper);
            box(b.x+1,b.y+1,b.w-2,b.h-2,hot?p.hover:selected?p.tint:p.paper,9,
                focus?p.accent:selected?p.tint:p.line);
            box(b.x+10,b.y+10,16,16,p.dark?tone.light:tone.base,8);
            if (selected) box(b.x+15,b.y+15,6,6,p.paper,3);
            label(b.x+31,b.y+down,b.w-37,b.h,b.label,selected?p.accent:p.ink,14,550,DT_CENTER);
            return;
        }
        if (b.style==ToggleOn || b.style==ToggleOff) {
            bool on=b.style==ToggleOn;
            auto fill=!b.enabled?p.disabled:hot?p.hover:p.paper;
            auto ink=b.enabled?(on?p.accent:p.ink):p.muted;
            background(p.paper);
            box(b.x+1,b.y+1,b.w-2,b.h-2,fill,9,focus?p.accent:0);
            auto caption=b.label;
            if (b.w<150) caption=caption.substr(0,caption.rfind(L"   "));
            label(b.x+6,b.y+down,b.w-62,b.h,caption,ink,14,500,DT_RIGHT);
            int x=b.x+b.w-46,y=b.y+(b.h-20)/2;
            box(x,y,38,20,on?p.accent:p.muted,10);
            box(x+(on?21:3),y+3,14,14,on?p.solidText:p.paper,7);
            return;
        }
        if (b.style==Choice || b.style==ChoiceOn) {
            bool selected=b.style==ChoiceOn;
            auto split=b.label.find(L'\n');
            background(p.paper);
            box(b.x+1,b.y+1,b.w-2,b.h-2,hot?p.hover:selected?p.tint:p.paper,10,
                selected||focus?p.accent:p.line);
            box(b.x+16,b.y+26,18,18,p.paper,9,selected?p.accent:p.muted);
            if (selected) box(b.x+20,b.y+30,10,10,p.accent,5);
            label(b.x+48,b.y+9+down,b.w-62,26,b.label.substr(0,split),selected?p.accent:p.ink,16,600);
            label(b.x+48,b.y+35+down,b.w-62,24,b.label.substr(split+1),p.muted,14);
            return;
        }
        if (b.style==Check || b.style==CheckOn) {
            bool on=b.style==CheckOn;
            background(p.paper);
            box(b.x+1,b.y+1,b.w-2,b.h-2,hot?p.hover:p.paper,7,focus?p.accent:0);
            const auto mark=b.enabled?p.accent:p.muted;
            box(b.x+9,b.y+9,18,18,on?mark:p.paper,5,on?mark:p.muted);
            if (on) label(b.x+9,b.y+8,18,19,L"✓",p.solidText,14,600,DT_CENTER);
            auto tab=b.label.find(L'\t');
            if (tab==Text::npos) label(b.x+37,b.y,b.w-43,b.h,b.label,p.ink,14);
            else {
                auto second=b.label.find(L'\t',tab+1);
                label(b.x+37,b.y,245,b.h,b.label.substr(0,tab),p.ink,14,500);
                label(b.x+288,b.y,120,b.h,b.label.substr(tab+1,second-tab-1),p.muted,13);
                label(b.x+408,b.y,b.w-419,b.h,b.label.substr(second+1),b.enabled?p.accent:p.muted,13,500,DT_RIGHT);
            }
            return;
        }
        if ((b.style>=CaptionMin && b.style<=CaptionRestore) || b.style==DialogClose) {
            auto ink=hot && (b.style==CaptionClose || b.style==DialogClose) ? p.red : p.ink;
            auto bg=b.style==DialogClose?p.paper:p.bg;
            background(bg);
            box(b.x+1,b.y+1,b.w-2,b.h-2,hot?p.hover:bg,9,focus?ink:0);
            using namespace Gdiplus;
            Graphics g(dc);
            g.SetSmoothingMode(SmoothingModeAntiAlias);
            g.ScaleTransform(dpi/96.f,dpi/96.f);
            g.TranslateTransform(float(b.x+b.w/2),float(b.y+b.h/2+down));
            Pen pen(opaque(ink),1.4f);
            if (b.style==CaptionMin) g.DrawLine(&pen,-6,0,6,0);
            else if (b.style==CaptionMax || b.style==CaptionRestore) {
                if (b.style==CaptionRestore) {
                    g.DrawRectangle(&pen,-6,-3,9,9);
                    Point points[]={{-3,-3},{-3,-6},{6,-6},{6,3},{3,3}};
                    g.DrawLines(&pen,points,5);
                } else g.DrawRectangle(&pen,-5,-5,10,10);
            } else {
                g.DrawLine(&pen,-5,-5,5,5);
                g.DrawLine(&pen,5,-5,-5,5);
            }
            return;
        }
        if (b.style>=MenuEntry) {
            bool current=b.style==MenuCurrent || b.style==TrayCurrent;
            const bool tray=b.style>=TrayEntry;
            background(p.paper);
            box(b.x+1,b.y+1,b.w-2,b.h-2,hot?p.hover:current?p.tint:p.paper,tray?6:9,focus?p.accent:0);
            label(b.x+(tray?10:14),b.y+down,b.w-(tray&&!current?20:42),b.h,b.label,
                  b.style==TrayExit?p.red:current?p.accent:p.ink,tray?13:15,500);
            if (current) label(b.x+b.w-26,b.y,20,b.h,L"✓",p.accent);
            return;
        }
        bool nav = b.style == Nav || b.style == Active;
        bool selected = b.style == Active;
        bool primary = b.style == Primary;
        bool soft = b.style == Soft || b.style == Danger || b.style==HeaderAction;
        Color fill = !b.enabled ? p.disabled : nav ? (hot || selected ? p.active : p.nav)
            : primary ? (hot ? p.hoverPrimary : p.accent) : hot ? p.hover :
            soft ? (b.style == Danger ? (p.dark ? 0x462939 : 0xffeff3) : p.tint) : p.paper;
        Color ink = !b.enabled ? p.muted : nav ? (selected ? p.tone.light : 0xd4e5f4)
            : primary ? p.solidText : b.style == Danger ? p.red : soft ? p.accent : p.ink;
        background(nav ? p.nav : b.style==HeaderAction ? p.bg : p.paper);
        box(b.x + 1, b.y + 1, b.w - 2, b.h - 2, fill, 9, focus ? ink :
            ((b.style == Outline || b.style==Selector) && b.enabled ? p.line : 0));
        if (b.style==Selector) {
            label(b.x+13,b.y+down,b.w-44,b.h,b.label,ink,14,500);
            using namespace Gdiplus;
            Graphics g(dc);
            g.SetSmoothingMode(SmoothingModeAntiAlias);
            g.ScaleTransform(dpi/96.f,dpi/96.f);
            Pen pen(opaque(p.muted),1.5f);
            int x=b.x+b.w-19,y=b.y+b.h/2;
            Point points[]={{x-4,y-2},{x,y+2},{x+4,y-2}};
            g.DrawLines(&pen,points,3);
            return;
        }
        if (nav) glyph(b.x + 14, b.y + (b.h - 20) / 2, b.id - 1, ink);
        int l = nav ? 46 : 5;
        label(b.x + l, b.y + (down ? 1 : 0), b.w - l - 5, b.h, b.label, ink,
              nav ? 16 : 14, selected || primary ? 600 : 500, nav ? DT_LEFT : DT_CENTER);
    }
};
inline LRESULT CALLBACK hoverButton(HWND hwnd,UINT msg,WPARAM w,LPARAM l,UINT_PTR id,DWORD_PTR hot) {
    if (msg==WM_ERASEBKGND) return TRUE; // The owner paints the entire button.
    if (msg==WM_MOUSEMOVE && !hot) {
        RECT rect{};
        GetClientRect(hwnd,&rect);
        TRACKMOUSEEVENT track{sizeof(track),TME_LEAVE,hwnd,0};
        if (PtInRect(&rect,{GET_X_LPARAM(l),GET_Y_LPARAM(l)}) && TrackMouseEvent(&track)) {
            SetWindowSubclass(hwnd,hoverButton,id,1);
            InvalidateRect(hwnd,nullptr,FALSE);
        }
    } else if (hot && (msg==WM_MOUSELEAVE || (msg==WM_ENABLE && !w) || (msg==WM_SHOWWINDOW && !w))) {
        SetWindowSubclass(hwnd,hoverButton,id,0);
        InvalidateRect(hwnd,nullptr,FALSE);
    }
    return DefSubclassProc(hwnd,msg,w,l);
}
inline void drawButton(const DRAWITEMSTRUCT& item,Button b,int dpi,int language,bool dark) {
    const RECT rect=item.rcItem;
    const int width=rect.right-rect.left, height=rect.bottom-rect.top;
    if (width<=0 || height<=0) return;
    DWORD_PTR hot=0;
    GetWindowSubclass(item.hwndItem,hoverButton,1,&hot);
    b.x=b.y=0;
    // WM_DRAWITEM is outside the parent window's back buffer (WS_CLIPCHILDREN).
    auto buffer=CreateCompatibleDC(item.hDC);
    auto bitmap=buffer ? CreateCompatibleBitmap(item.hDC,width,height) : nullptr;
    auto old=bitmap ? SelectObject(buffer,bitmap) : nullptr;
    Surface{old?buffer:item.hDC,dpi,language,{dark}}.button(b,hot && b.enabled,
        (item.itemState & ODS_SELECTED)!=0,(item.itemState & ODS_FOCUS)!=0,&rect);
    if (old) {
        BitBlt(item.hDC,rect.left,rect.top,width,height,buffer,0,0,SRCCOPY);
        SelectObject(buffer,old);
    }
    if (bitmap) DeleteObject(bitmap);
    if (buffer) DeleteDC(buffer);
}
inline Text pick(HWND window, const wchar_t* filter, bool save = false, bool certificate = false,
                 const Text& initial={}) {
    wchar_t file[32768]{};
    if (certificate) wcscpy_s(file,L"server.cer");
    else if (initial.size()<std::size(file)) wcscpy_s(file,initial.c_str());
    OPENFILENAMEW dialog{};
    dialog.lStructSize = sizeof dialog;
    dialog.hwndOwner = window;
    dialog.lpstrFile = file;
    dialog.nMaxFile = DWORD(std::size(file));
    dialog.lpstrFilter = filter;
    dialog.Flags = OFN_NOCHANGEDIR | OFN_PATHMUSTEXIST | OFN_EXPLORER |
                   (save ? OFN_OVERWRITEPROMPT : OFN_FILEMUSTEXIST);
    if (save) dialog.lpstrDefExt = certificate ? L"cer" : L"zip";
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
