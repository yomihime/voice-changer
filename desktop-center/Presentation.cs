using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;
using Microsoft.Win32;

namespace VoiceChanger {
    // Match the two native apps without requiring their DLLs or a running Host.
    sealed class Colors {
        public readonly Color Canvas,Paper,Ink,Muted,Line,Tint,Accent,Nav,OnAccent,Disabled,Error;
        static Color RGB(int hex) {return Color.FromArgb(255,Color.FromArgb(hex));}
        public Colors(bool dark,int index) {
            int[,] tones={
                {0xbf326b,0xffa6ca,0xffe7f0,0x562940,0x36223b,0xfff6fa},
                {0x7643be,0xd3b5ff,0xefe6ff,0x433061,0x28213f,0xf8f6ff},
                {0x007662,0x71e7cc,0xdbf8ee,0x164840,0x103436,0xf2fbf8},
                {0x126eae,0x8fd6ff,0xe0f2ff,0x193f5d,0x142b44,0xf2f8ff},
                {0x875400,0xffda64,0xffefb4,0x51401a,0x392c20,0xfffbee}
            };
            if(index<0 || index>=tones.GetLength(0))index=0;
            Accent=RGB(tones[index,dark?1:0]);Tint=RGB(tones[index,dark?3:2]);
            Nav=RGB(tones[index,4]);Canvas=RGB(dark?0x151824:tones[index,5]);
            Paper=RGB(dark?0x192836:0xffffff);Ink=RGB(dark?0xeff6ff:0x142e47);
            Muted=RGB(dark?0xacbfd0:0x536b81);Line=RGB(dark?0x405264:0xdce8f1);
            OnAccent=RGB(dark?0x092536:0xffffff);Disabled=RGB(dark?0x273947:0xe7edf3);
            Error=RGB(dark?0xff8da4:0xb32e49);
        }
        public static Colors Read(string folder,bool client) {
            int accent=0;
            string theme="";
            try {
                var path=Install.Child(folder,client?"config/client.json":".runtime/server-gui/settings.json");
                if(File.Exists(path)) {
                    var data=Catalog.Json.Deserialize<Dictionary<string,object>>(Encoding.UTF8.GetString(Catalog.Manifest(path)));
                    object value;
                    if(data.TryGetValue("theme",out value))theme=Convert.ToString(value);
                    if(data.TryGetValue("accent",out value) && value is int)accent=(int)value;
                }
            } catch(Exception) {} // Corrupt preferences must not prevent repair.
            bool dark=theme=="dark" || theme=="2";
            if(theme!="dark" && theme!="light" && theme!="1" && theme!="2")try {
                dark=Equals(Registry.GetValue(@"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize","AppsUseLightTheme",1),0);
            } catch(Exception) {}
            return new Colors(dark,accent);
        }
        public static void Box(Graphics g,Rectangle r,float radius,Color fill,Color line,float stroke=1) {
            var smooth=g.SmoothingMode;
            g.SmoothingMode=SmoothingMode.AntiAlias;
            float d=Math.Min(2*radius,Math.Min(r.Height-1,r.Width-1));
            if(d<=0)return;
            using(var path=new GraphicsPath()) {
                path.AddArc(r.X,r.Y,d,d,180,90);
                path.AddArc(r.Right-1-d,r.Y,d,d,270,90);
                path.AddArc(r.Right-1-d,r.Bottom-1-d,d,d,0,90);
                path.AddArc(r.X,r.Bottom-1-d,d,d,90,90);
                path.CloseFigure();
                using(var brush=new SolidBrush(fill))g.FillPath(brush,path);
                if(line.A!=0)using(var pen=new Pen(line,stroke))g.DrawPath(pen,path);
            }
            g.SmoothingMode=smooth;
        }
    }

    enum Kind { Normal, Primary, Link, Launch, Minimize, Close }
    sealed class ActionButton : Button {
        readonly Colors c;
        readonly Kind kind;
        bool over,down;
        public ActionButton(Colors colors,Kind style) {
            c=colors;kind=style;Cursor=Cursors.Hand;
            FlatStyle=FlatStyle.Flat;FlatAppearance.BorderSize=0;
            UseMnemonic=false;DoubleBuffered=true;
        }
        protected override void OnMouseEnter(EventArgs e) {base.OnMouseEnter(e);over=true;Invalidate();}
        protected override void OnMouseLeave(EventArgs e) {base.OnMouseLeave(e);over=down=false;Invalidate();}
        protected override void OnMouseDown(MouseEventArgs e) {base.OnMouseDown(e);down=e.Button==MouseButtons.Left;Invalidate();}
        protected override void OnMouseUp(MouseEventArgs e) {down=false;Invalidate();base.OnMouseUp(e);}
        protected override void OnMouseCaptureChanged(EventArgs e) {down=false;base.OnMouseCaptureChanged(e);Invalidate();}
        protected override void OnPaint(PaintEventArgs e) {
            var g=e.Graphics;
            bool caption=kind==Kind.Close || kind==Kind.Minimize;
            bool primary=kind==Kind.Primary;
            Color bg=caption?c.Nav:primary?c.Accent:kind==Kind.Launch?c.Tint:kind==Kind.Link?BackColor:c.Paper;
            Color fg=caption?Color.White:primary?c.OnAccent:kind==Kind.Normal?c.Ink:c.Accent;
            Color line=kind==Kind.Normal?c.Line:Color.Transparent;
            if(!Enabled) {fg=c.Muted;bg=kind==Kind.Link?BackColor:c.Disabled;line=Color.Transparent;}
            else if(over || down) {
                bg=caption?(kind==Kind.Close?Color.FromArgb(190,43,76):Color.FromArgb(90,82,110)):primary?ControlPaint.Dark(bg,.13f):c.Tint;
                if(down)bg=ControlPaint.Dark(bg,.12f);
            }
            if(Focused && ShowFocusCues)line=caption || primary?fg:c.Accent;
            g.Clear(BackColor);
            Colors.Box(g,ClientRectangle,Height*.23f,bg,line,Math.Max(1,Height/30f));
            if(caption) {
                g.SmoothingMode=SmoothingMode.AntiAlias;
                int x=Width/2,y=Height/2,k=Height/6;
                using(var pen=new Pen(fg,Math.Max(1.5f,Height/23f))) {
                    if(kind==Kind.Close) {g.DrawLine(pen,x-k,y-k,x+k,y+k);g.DrawLine(pen,x-k,y+k,x+k,y-k);}
                    else g.DrawLine(pen,x-k,y,x+k,y);
                }
            } else TextRenderer.DrawText(g,Text,Font,ClientRectangle,fg,TextFormatFlags.HorizontalCenter|
                TextFormatFlags.VerticalCenter|TextFormatFlags.SingleLine|TextFormatFlags.NoPrefix);
        }
    }

    // Keep native keyboard navigation, search and screen-reader semantics.
    sealed class Choice : ComboBox {
        public Colors Skin;
        public Choice() {
            DropDownStyle=ComboBoxStyle.DropDownList;
            DrawMode=DrawMode.OwnerDrawFixed;IntegralHeight=true;
            // Paint the closed face once. Native painting followed by CreateGraphics
            // exposed the stock selector between the two draws on startup.
            SetStyle(ControlStyles.UserPaint|ControlStyles.AllPaintingInWmPaint|
                ControlStyles.OptimizedDoubleBuffer|ControlStyles.ResizeRedraw,true);
            Cursor=Cursors.Hand;
        }
        protected override void OnDrawItem(DrawItemEventArgs e) {
            if(e.Index<0 || Skin==null)return;
            bool active=(e.State&DrawItemState.Selected)!=0;
            using(var b=new SolidBrush(active?Skin.Tint:Skin.Paper))e.Graphics.FillRectangle(b,e.Bounds);
            var r=e.Bounds;r.X+=r.Height/4;r.Width-=r.Height/4;
            TextRenderer.DrawText(e.Graphics,GetItemText(Items[e.Index]),Font,r,active?Skin.Accent:Skin.Ink,
                TextFormatFlags.SingleLine|TextFormatFlags.VerticalCenter|TextFormatFlags.EndEllipsis|TextFormatFlags.NoPrefix);
        }
        protected override void OnDropDown(EventArgs e) {base.OnDropDown(e);Invalidate();}
        protected override void OnDropDownClosed(EventArgs e) {base.OnDropDownClosed(e);Invalidate();}
        protected override void OnSelectedIndexChanged(EventArgs e) {base.OnSelectedIndexChanged(e);Invalidate();}
        protected override void OnGotFocus(EventArgs e) {base.OnGotFocus(e);Invalidate();}
        protected override void OnLostFocus(EventArgs e) {base.OnLostFocus(e);Invalidate();}
        protected override void OnPaint(PaintEventArgs e) {
            base.OnPaint(e);
            if(Skin==null)return;
            var g=e.Graphics;
            Colors.Box(g,ClientRectangle,Height*.22f,Enabled?Skin.Paper:Skin.Disabled,
                Focused || DroppedDown?Skin.Accent:Skin.Line,Math.Max(1,Height/29f));
            int x=Width-Height/2,y=Height/2,d=Height/8;
            var r=new Rectangle(Height/4,0,Math.Max(0,Width-Height*5/4),Height);
            TextRenderer.DrawText(g,Text,Font,r,Enabled?Skin.Ink:Skin.Muted,
                TextFormatFlags.VerticalCenter|TextFormatFlags.SingleLine|TextFormatFlags.NoPrefix|TextFormatFlags.EndEllipsis);
            g.SmoothingMode=SmoothingMode.AntiAlias;
            using(var pen=new Pen(Skin.Muted,Math.Max(1.4f,Height/20f))) {
                if(DroppedDown)d=-d;
                g.DrawLines(pen,new[]{new Point(x-d,y-d/2),new Point(x,y+d/2),new Point(x+d,y-d/2)});
            }
        }
    }
    // Never put a fake percentage on work without a known length.
    sealed class Meter : Control {
        public Colors Skin;
        readonly Timer clock=new Timer { Interval=16 };
        readonly System.Diagnostics.Stopwatch age=new System.Diagnostics.Stopwatch();
        int value;
        [DllImport("user32.dll")]
        static extern bool SystemParametersInfo(uint action,uint unused,out int enabled,uint flags);
        internal static bool Motion {
            get {
                int enabled;
                return !SystemInformation.HighContrast &&
                    SystemParametersInfo(0x1042,0,out enabled,0) && enabled!=0; // SPI_GETCLIENTAREAANIMATION
            }
        }
        public int Value {
            get {return value;}
            set {
                this.value=Math.Max(-1,Math.Min(100,value));
                AccessibleDescription=this.value<0?"":this.value+"%";
                if(this.value<0 && Motion) {
                    if(!clock.Enabled) {age.Restart();clock.Start();}
                } else {clock.Stop();age.Reset();}
                Invalidate();
            }
        }
        public Meter() {
            DoubleBuffered=true;AccessibleRole=AccessibleRole.ProgressBar;TabStop=false;
            clock.Tick+=delegate{if(Visible)Invalidate();};
        }
        protected override void Dispose(bool disposing) {
            if(disposing)clock.Dispose();
            base.Dispose(disposing);
        }
        protected override void OnPaint(PaintEventArgs e) {
            e.Graphics.Clear(BackColor);
            Colors.Box(e.Graphics,ClientRectangle,Height/2f,Skin.Line,Color.Transparent);
            if(value<0) {
                int span=Width/4;
                double t=age.IsRunning ? .5-.5*Math.Cos(age.Elapsed.TotalSeconds*5) : .5;
                Colors.Box(e.Graphics,new Rectangle((int)((Width-span)*t),0,span,Height),Height/2f,Skin.Accent,Color.Transparent);
            } else if(value>0)Colors.Box(e.Graphics,new Rectangle(0,0,Math.Max(2,value*Width/100),Height),Height/2f,Skin.Accent,Color.Transparent);
        }
    }

    // Separate STA so that the first paint and its message pump do not wait for
    // control creation, local receipts or the first load of the catalog parser.
    sealed class Startup : IDisposable {
        volatile bool done;
        public Startup(string root,string app,Dictionary<string,string> opts) {
            string lang,source,data;
            if(!opts.TryGetValue("--lang",out lang))lang=System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName;
            opts.TryGetValue("--source",out source);
            opts.TryGetValue("--data-dir",out data);
            string folder=app=="client"?root:!String.IsNullOrEmpty(data)?data:!String.IsNullOrEmpty(source)?source:root;
            var thread=new System.Threading.Thread(new System.Threading.ThreadStart(delegate{
                try {
                    var skin=Colors.Read(folder,app=="client");
                    if(done)return;
                    using(var window=new Intro(skin,lang))
                    using(var poll=new Timer{Interval=16}) {
                        poll.Tick+=delegate{if(done)window.Close();};
                        if(done)return;
                        poll.Start();
                        Application.Run(window);
                    }
                } catch(Exception ex) {
                    // A failure in the optional preview cannot block repair.
                    System.Diagnostics.Trace.WriteLine(ex.Message);
                }
            }));
            thread.IsBackground=true;
            thread.SetApartmentState(System.Threading.ApartmentState.STA);
            thread.Start();
        }
        public void Dispose() {done=true;}

        sealed class Intro : Form {
            static readonly int[] waveform={10,21,14,24,11};
            readonly Colors colors;
            readonly Font title,caption;
            readonly string label;
            readonly float scale;
            public Intro(Colors skin,string lang) {
                colors=skin;
                label=lang=="zh"?"正在读取本机组件…":lang=="en"?"Reading installed components…":"インストール済みの構成を確認中…";
                Text="Voice Changer";AccessibleName=label;
                DoubleBuffered=true;BackColor=skin.Paper;ForeColor=skin.Ink;
                FormBorderStyle=FormBorderStyle.None;ShowInTaskbar=false;StartPosition=FormStartPosition.CenterScreen;
                AutoScaleMode=AutoScaleMode.None;
                using(var g=CreateGraphics())scale=g.DpiX/96f;
                ClientSize=new Size(Px(350),Px(138));
                title=new Font("Segoe UI",Px(21),FontStyle.Bold,GraphicsUnit.Pixel);
                caption=new Font("Segoe UI",Px(14),GraphicsUnit.Pixel);
                Controls.Add(new Meter{Skin=skin,BackColor=skin.Paper,AccessibleName=label,
                    Bounds=new Rectangle(Px(26),Px(104),Px(298),Px(6)),Value=-1});
            }
            int Px(int n) {return (int)Math.Round(n*scale);}
            protected override bool ShowWithoutActivation {get{return true;}}
            protected override void OnPaint(PaintEventArgs e) {
                var g=e.Graphics;
                using(var pen=new Pen(colors.Line))g.DrawRectangle(pen,0,0,Width-1,Height-1);
                for(int i=0;i<5;i++) {
                    int h=waveform[i];
                    Colors.Box(g,new Rectangle(Px(26+i*6),Px(39-h/2),Px(4),Px(h)),Px(2),colors.Accent,Color.Transparent);
                }
                TextRenderer.DrawText(g,Text,title,new Point(Px(62),Px(24)),colors.Ink);
                TextRenderer.DrawText(g,label,caption,new Point(Px(24),Px(66)),colors.Muted);
            }
            protected override void Dispose(bool disposing) {
                if(disposing){title.Dispose();caption.Dispose();}
                base.Dispose(disposing);
            }
        }
    }

    sealed partial class Center {
        const int Width96=716, Height96=612;
        readonly ToolTip tips=new ToolTip();
        readonly Dictionary<Control,Rectangle> bounds=new Dictionary<Control,Rectangle>();
        readonly Dictionary<Control,int> sizes=new Dictionary<Control,int>();
        // WinForms may retain the original Font when assigned an equal one.
        // Keep shared fonts alive until all controls have been destroyed.
        readonly Dictionary<int,Font> fonts=new Dictionary<int,Font>();
        Colors colors;
        float zoom=1;
        Bitmap brand;

        protected override CreateParams CreateParams {
            get {
                var p=base.CreateParams;
                // Form.DoubleBuffered alone does not cover separate child HWNDs.
                p.ExStyle|=0x02000000; // WS_EX_COMPOSITED
                return p;
            }
        }

        [DllImport("user32.dll")] static extern uint GetDpiForWindow(IntPtr handle);
        [DllImport("user32.dll")] static extern bool RedrawWindow(IntPtr handle,IntPtr rect,IntPtr region,uint flags);
        [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr h,int id,ref int value,int size);
        int CurrentDpi() {
            try {return (int)GetDpiForWindow(Handle);}
            catch(EntryPointNotFoundException) {using(var g=CreateGraphics())return (int)g.DpiX;}
        }
        int Px(float n) {return (int)Math.Round(n*zoom);}
        Rectangle Scaled(int x,int y,int width,int height) {
            return Rectangle.FromLTRB(Px(x),Px(y),Px(x+width),Px(y+height));
        }
        Font Face(int size) {
            Font result;
            int key=Px(size*64);
            if(!fonts.TryGetValue(key,out result)) {
                string family=lang=="zh"?"Microsoft YaHei UI":lang=="ja"?"Yu Gothic UI":"Segoe UI";
                result=new Font(family,Math.Abs(key)/64f,size<0?FontStyle.Bold:FontStyle.Regular,GraphicsUnit.Pixel);
                fonts.Add(key,result);
            }
            return result;
        }
        void Place(Control control,int x,int y,int w,int h,int size=14) {
            bounds.Add(control,new Rectangle(x,y,w,h));
            sizes.Add(control,size);
            Controls.Add(control);
        }
        void ScaleWindow(int dpi,Rectangle work) {
            // Recompute from 96-dpi units, including when moved to another display.
            zoom=Math.Max(.5f,Math.Min(dpi/96f,Math.Min((work.Width-20f)/Width96,(work.Height-20f)/Height96)));
            SuspendLayout();
            Font=Face(14);
            ClientSize=new Size(Px(Width96),Px(Height96));
            foreach(var pair in bounds) {
                var c=pair.Key;
                c.Font=Face(sizes[c]);
                var r=pair.Value;
                var box=Scaled(r.X,r.Y,r.Width,r.Height);
                var choice=c as Choice;
                if(choice!=null) {
                    choice.ItemHeight=Math.Max(choice.Font.Height+2,Px(36)-SystemInformation.Border3DSize.Height*2-2);
                }
                c.Bounds=box;
                if(choice!=null)c.Top=box.Top+(box.Height-choice.Height)/2;
            }
            ResumeLayout(false);
            Invalidate(true);
        }
        void SetupWindow() {
            SuspendLayout();
            Text="Voice Changer   /   "+T("组件与更新","更新センター","Components");
            if(Catalog.Key.unsignedAlpha)Text=T("组件中心 · 未签名 Alpha","更新 · 未署名 Alpha","Updates · Unsigned Alpha");
            var folder=app=="client"?root:Data;
            if(app=="server" && source!="" && String.Equals(folder,Path.Combine(source,".runtime","offline"),StringComparison.OrdinalIgnoreCase))
                folder=source;
            colors=Colors.Read(folder,app=="client");
            AutoScaleMode=AutoScaleMode.None;
            DoubleBuffered=true;
            // Keep the native surface invisible until its child windows have painted.
            Opacity=0;
            ForeColor=colors.Ink;BackColor=colors.Canvas;
            MaximizeBox=false;FormBorderStyle=FormBorderStyle.None;StartPosition=FormStartPosition.CenterScreen;
            // The management form can be loaded from an updater helper or test harness.
            using(var icon=Icon.ExtractAssociatedIcon(typeof(Center).Assembly.Location)) {
                if(icon!=null) {Icon=(Icon)icon.Clone();brand=icon.ToBitmap();}
            }
        }
        void CaptionButtons() {
            ButtonAt(T("最小化","最小化","Minimize"),618,13,38,()=>WindowState=FormWindowState.Minimized,Kind.Minimize,false);
            ButtonAt(T("关闭","閉じる","Close"),662,13,38,Close,Kind.Close,false);
        }
        protected override void OnLoad(EventArgs e) {
            var work=Screen.FromControl(this).WorkingArea;
            Location=new Point(work.Left+(work.Width-Width)/2,work.Top+(work.Height-Height)/2);
            base.OnLoad(e);
        }
        protected override void OnShown(EventArgs e) {
            // Present the complete hierarchy before Shown can start a feed check.
            try {
                RedrawWindow(Handle,IntPtr.Zero,IntPtr.Zero,0x0001|0x0080|0x0100); // INVALIDATE | ALLCHILDREN | UPDATENOW
            } finally {Opacity=1;}
            base.OnShown(e);
        }
        protected override void OnHandleCreated(EventArgs e) {
            base.OnHandleCreated(e);
            int round=2;
            DwmSetWindowAttribute(Handle,33,ref round,sizeof(int));
        }
        protected override void WndProc(ref Message m) {
            if(m.Msg==0x02E0 && colors!=null) { // WM_DPICHANGED
                var suggested=(NativeRect)Marshal.PtrToStructure(m.LParam,typeof(NativeRect));
                var work=Screen.FromRectangle(Rectangle.FromLTRB(suggested.Left,suggested.Top,suggested.Right,suggested.Bottom)).WorkingArea;
                ScaleWindow((int)(m.WParam.ToInt64()&0xffff),work);
                Location=new Point(Math.Max(work.Left,Math.Min(work.Right-Width,suggested.Left)),
                                   Math.Max(work.Top,Math.Min(work.Bottom-Height,suggested.Top)));
                m.Result=IntPtr.Zero;
                return;
            }
            base.WndProc(ref m);
            if(m.Msg==0x0084 && m.Result==(IntPtr)1) { // WM_NCHITTEST
                var p=PointToClient(new Point(unchecked((int)m.LParam.ToInt64())));
                if(p.Y<Px(60) && GetChildAtPoint(p)==null)m.Result=(IntPtr)2;
            }
        }
        [StructLayout(LayoutKind.Sequential)]
        struct NativeRect {public int Left,Top,Right,Bottom;}
        protected override void OnPaint(PaintEventArgs e) {
            base.OnPaint(e);
            if(colors==null)return;
            var g=e.Graphics;
            using(var brush=new SolidBrush(colors.Nav))g.FillRectangle(brush,0,0,Width,Px(60));
            if(brand!=null)g.DrawImage(brand,Scaled(18,10,40,40));
            TextRenderer.DrawText(g,Text,Face(-16),Scaled(67,0,249,60),Color.White,
                TextFormatFlags.NoPrefix|TextFormatFlags.SingleLine|TextFormatFlags.EndEllipsis|TextFormatFlags.VerticalCenter);
            foreach(var r in new[]{Scaled(20,76,676,124),Scaled(20,212,676,112),Scaled(20,336,676,142)})
                Colors.Box(g,r,14*zoom,colors.Paper,colors.Line,zoom);
            if(route.SelectedIndex==2)
                Colors.Box(g,Scaled(270,275,404,36),8*zoom,colors.Paper,proxy.Focused?colors.Accent:colors.Line,zoom);
        }
        void Selector(Choice c,int x,int y) {
            c.Skin=colors;c.BackColor=colors.Paper;c.ForeColor=colors.Ink;
            Place(c,x,y,208,36,15);
        }
        Label LabelAt(string text,int x,int y,int w,int h,int size,bool bold=false) {
            var l=new Label{Text=text,AutoEllipsis=true,UseMnemonic=false,BackColor=colors.Paper,
                TextAlign=ContentAlignment.MiddleLeft};
            Place(l,x,y,w,h,bold?-size:size);
            return l;
        }
        Button ButtonAt(string text,int x,int y,int w,Action handler,Kind kind=Kind.Normal,bool lockBusy=true) {
            bool caption=kind==Kind.Close || kind==Kind.Minimize;
            var b=new ActionButton(colors,kind){AccessibleName=text,Text=caption?"":text,
                BackColor=y<60?colors.Nav:y>500?colors.Canvas:colors.Paper};
            b.Click+=delegate{try {handler();} catch(Exception ex) {Status(ErrorMessage(ex),true);}};
            Place(b,x,y,w,kind==Kind.Link?32:y<60?34:38,kind==Kind.Link?14:15);
            if(lockBusy)busyControls.Add(b);
            if(caption)tips.SetToolTip(b,text);
            return b;
        }
        protected override void Dispose(bool disposing) {
            base.Dispose(disposing);
            if(disposing) {
                tips.Dispose();
                if(brand!=null)brand.Dispose();
                foreach(var font in fonts.Values)font.Dispose();
                fonts.Clear();
            }
        }
    }

}
