using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Diagnostics;
using System.Linq;
using System.Net;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace VoiceChanger {
    static class Program {
        public static string Local(string path) {
            if(!Path.IsPathRooted(path) || path.StartsWith(@"\\") || path.IndexOf('"')>=0 || path.Length<3 ||
                path[1]!=':' || (path[2]!='\\' && path[2]!='/') || path.IndexOf(':',2)>=0)
                throw new IOException("Choose a local path");
            path=Path.GetFullPath(path);
            var drive=new DriveInfo(Path.GetPathRoot(path));
            if(drive.DriveType!=DriveType.Fixed && drive.DriveType!=DriveType.Removable && drive.DriveType!=DriveType.Ram)
                throw new IOException("Choose a local drive");
            var at=Path.GetPathRoot(path);
            foreach(var part in path.Substring(at.Length).Split('\\')) {
                at=Path.Combine(at,part);
                Install.Plain(at);
            }
            return path;
        }
        public static string Helper(string dir) {
            var current=Application.ExecutablePath;
            var hash=Catalog.Hash(current);
            string path=Install.Child(dir,".desktop/tools/"+hash+"/"+Install.Center);
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            if(!File.Exists(path)) {
                try {File.Copy(current,path);}
                catch(IOException) {if(!File.Exists(path))throw;}
            }
            if(Catalog.Hash(path)!=hash)throw new InvalidDataException("Invalid update helper");
            return path;
        }
        [STAThread] static int Main(string[] args) {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            var opts=new Dictionary<string,string>();
            try {
                for(int i=0;i<args.Length;i+=2) opts.Add(args[i],args[i+1]);
                if(!opts.ContainsKey("--root")) opts["--root"]=AppDomain.CurrentDomain.BaseDirectory;
                string root=Local(opts["--root"]).TrimEnd('\\');
                string app=opts.ContainsKey("--app")?opts["--app"]:Install.Read(root,
                    File.Exists(Path.Combine(root,Install.Exe("server")))?"server":"client",false).app;
                Install.Exe(app);
                string action=opts.ContainsKey("--action")?opts["--action"]:"manage";
                if(action!="open" && action!="apply" && !opts.ContainsKey("--source") &&
                    String.Equals(Path.GetDirectoryName(Application.ExecutablePath),root,StringComparison.OrdinalIgnoreCase)) {
                    // Run the management window outside the files it might replace.
                    var tool=Helper(root);
                    opts["--app"]=app;opts["--root"]=root;
                    if(action=="recover") opts["--launch"]="1";
                    string command=String.Join(" ",opts.Select(o=>o.Key+" \""+o.Value.TrimEnd('\\').Replace("\"","")+"\""));
                    Process.Start(new ProcessStartInfo(tool,command){UseShellExecute=false,WorkingDirectory=Path.GetDirectoryName(tool)});
                    return 0;
                }
                if(action=="apply" || action=="recover") {
                    if(action=="apply") Install.Apply(root,app,Local(opts["--index"]),Local(opts["--archive"]),
                        opts.ContainsKey("--peer")?Local(opts["--peer"]):null);
                    else {
                        // The affected EXE just delegated recovery and is returning
                        // from its entry point. Wait briefly for its image to close.
                        for(int i=0;i<40;i++) {
                            try {
                                string path=Install.Child(root,Install.Exe(app));
                                if(File.Exists(path)) using(File.Open(path,FileMode.Open,FileAccess.ReadWrite,FileShare.None)) {}
                                break;
                            } catch(IOException) {Thread.Sleep(100);}
                        }
                        Install.Recover(root,app);
                        if(opts.ContainsKey("--launch")) {
                            Install.Read(root,app,true);
                            Process.Start(new ProcessStartInfo(Path.Combine(root,Install.Exe(app))){UseShellExecute=false,WorkingDirectory=root});
                        }
                    }
                    return 0;
                }
                using(var intro=action=="open"?null:new Startup(root,app,opts))
                using(var form=new Center(root,app,opts)) {
                    if(action=="open" && form.OpenPeer()) return 0;
                    if(intro!=null)form.Shown+=delegate{intro.Dispose();};
                    Application.Run(form);
                }
                return 0;
            } catch(Exception ex) {
                if(opts.ContainsKey("--action") && opts["--action"]=="apply")
                    Console.Error.WriteLine(ex.Message);
                else
                    MessageBox.Show(ex.Message,"Voice Changer",MessageBoxButtons.OK,MessageBoxIcon.Warning);
                return 1;
            }
        }
    }

    sealed partial class Center : Form {
        readonly string app,peer,root,source,lang,action,dataDir;
        readonly int port;
        readonly Choice targets=new Choice(),route=new Choice(),channel=new Choice();
        readonly TextBox proxy=new TextBox(),notes=new TextBox();
        readonly Label info,status,detail,channelHint;
        readonly Meter progress=new Meter();
        readonly List<Control> busyControls=new List<Control>();
        readonly Button stop,apply,download,check,launch,save;
        CancellationTokenSource cancel;
        Index catalog;
        readonly Dictionary<string,StableFeeds.Snapshot> snapshots=new Dictionary<string,StableFeeds.Snapshot>();
        string feedStatus,prerequisites;
        byte[] raw;
        string ready,readyIndex,readyId,readyDir,readyHash;
        bool closePending,busy,onlineCatalog,newerInstalled;
        string T(string zh,string ja,string en) {return lang=="zh"?zh:lang=="ja"?ja:en;}
        static string Option(Dictionary<string,string> opts,string k,string def="") {return opts.ContainsKey(k)?opts[k]:def;}
        string[] componentIds;
        string Target {get{return componentIds[targets.SelectedIndex];}}
        string ChannelFile {get{return Install.Child(root,".desktop/channel.txt");}}
        string Feed {
            get {
                if(!Catalog.HasChannels)return Catalog.Key.feed;
                return channel.SelectedIndex==0?Catalog.Stable:channel.SelectedIndex==1?Catalog.Preview:"";
            }
        }
        void LoadChannel() {
            channel.DropDownStyle=ComboBoxStyle.DropDownList;
            channel.AccessibleName=T("更新渠道","更新チャンネル","Update channel");
            if(StableFeeds.Enabled) {
                channel.Items.Add("Stable");
                channel.SelectedIndex=0;
                return;
            }
            if(!Catalog.HasChannels) {
                channel.Items.Add(Feed==""?T("本地开发版 · 离线","開発版 · オフライン","Local build · Offline"):
                    Catalog.Key.unsignedAlpha?"Alpha":T("固定更新源","固定の配布元","Fixed feed"));
                channel.SelectedIndex=0;
                return;
            }
            channel.Items.AddRange(new[]{"Stable","Preview"});
            try {
                var file=ChannelFile;
                var saved=File.Exists(file)?Encoding.UTF8.GetString(Catalog.Manifest(file)):
                    Catalog.Key.feed==Catalog.Stable?"stable":"preview";
                channel.SelectedIndex=Array.IndexOf(new[]{"stable","preview"},saved);
            } catch(Exception) {channel.SelectedIndex=-1;}
            channel.SelectedIndexChanged+=delegate {
                if(channel.SelectedIndex<0)return;
                ClearCatalog();
                try {
                    Install.Text(ChannelFile,channel.SelectedIndex==0?"stable":"preview");
                    Status(T("已保存渠道。请手动检查更新。","保存しました。「更新の確認」を選んでください。","Channel saved. Select Check updates to refresh."));
                } catch(Exception ex) {
                    channel.SelectedIndex=-1;
                    Status(ErrorMessage(ex),true);
                }
                RefreshState();
            };
        }
        string ChannelDescription() {
            if(StableFeeds.Enabled)return StableFeeds.Owner(Target)+" · windows-x64";
            if(!Catalog.HasChannels)
                return Feed==""?T("请导入与 desktop.json 配套的离线 ZIP。","desktop.json と同じ場所にある ZIP を選択してください。","Import an offline ZIP alongside desktop.json."):
                    Catalog.Key.unsignedAlpha?T("请将签名版解压到新目录，保留 Alpha。","署名版は別の場所に展開し、Alpha を残してください。","Keep Alpha. Extract the signed desktop ZIP to a new folder."):Feed;
            if(Feed=="")return T("无法读取更新渠道，请重新选择。","更新チャンネルを読み込めません。選び直してください。","Cannot read update channel. Select it again.");
            return Feed==Catalog.Stable?T("更新渠道 · 仅正式版","更新チャンネル · 正式版のみ","Update channel · Stable releases only"):
                T("更新渠道 · 正式版和预览版","更新チャンネル · 正式版とプレビュー版","Update channel · Stable and preview releases");
        }
        sealed class Registry {
            public Engine current {get;set;}
            public Dictionary<string,Registry> inactive {get;set;}
        }
        sealed class Engine {
            public string engine_id {get;set;}
            public string version {get;set;}
            public string sha256 {get;set;}
        }
        Engine InstalledEngineRecord(string id) {
            var data=app=="server" || dataDir!="" || source!="" ? Data : Destination("server");
            var path=Install.Child(data,"state/active.json");
            if(!File.Exists(path)) return null;
            var state=Catalog.Json.Deserialize<Registry>(Encoding.UTF8.GetString(Catalog.Manifest(path)));
            Registry record;
            if(state.current!=null && (state.current.engine_id??"vcc")==id)return state.current;
            if(state.inactive!=null && state.inactive.TryGetValue(id,out record) && record.current!=null)
                return record.current;
            return null;
        }
        string InstalledEngine(string id) {
            var record=InstalledEngineRecord(id);
            return record==null?null:record.version;
        }
        int EngineIndex() {
            // Suggest an update to the active engine. Older VCC receipts omit engine_id.
            try {
                var path=Install.Child(Data,"state/active.json");
                if(File.Exists(path)) {
                    var saved=Catalog.Json.Deserialize<Registry>(Encoding.UTF8.GetString(Catalog.Manifest(path)));
                    if(saved!=null && saved.current!=null) {
                        int index=Array.IndexOf(componentIds,saved.current.engine_id??"vcc",2);
                        if(index>=2)return index;
                    }
                }
            } catch(Exception) { /* A broken receipt must not prevent obtaining a repair package. */ }
            return Array.IndexOf(componentIds,"rvc-hybrid");
        }
        string Data {get{return dataDir!=""?dataDir:source==""?root:Path.Combine(source,".runtime","offline");}}
        string Remember {get{return Install.Child(root,".desktop/peer.txt");}}
        string Original(string id) {
            return Path.GetFullPath(Path.Combine(source,id=="server"?".runtime/native-server":"client/frontend/build/native-x64"));
        }
        string PeerPath() {
            if(File.Exists(Remember)) {
                string exe=Program.Local(File.ReadAllText(Remember).Trim());
                if(!String.Equals(Path.GetFileName(exe),Install.Exe(peer),StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Invalid peer path");
                return Path.GetDirectoryName(exe);
            }
            if(source!="") return Original(peer);
            var dir=new DirectoryInfo(root);
            if(dir.Parent!=null && String.Equals(dir.Name,Install.Display(app),StringComparison.OrdinalIgnoreCase)) {
                var sibling=Program.Local(Path.Combine(dir.Parent.FullName,Install.Display(peer)));
                if(File.Exists(Path.Combine(sibling,Install.Exe(peer)))) return sibling;
            }
            return Install.Child(root,Install.Display(peer));
        }
        string Destination(string id) {
            if(id==app) return root;
            if(id==peer) {
                var dest=PeerPath();
                if(SourcePath(dest,id) && !File.Exists(Path.Combine(dest,Install.Exe(id))))
                    return Install.Child(root,Install.Display(id));
                return dest;
            }
            var server=app=="server"?root:PeerPath();
            if(SourcePath(server,"server")) server=source;
            return Install.Child(server,"packages");
        }
        bool SourcePath(string path,string id) {
            return source!="" && String.Equals(path,Original(id),StringComparison.OrdinalIgnoreCase);
        }
        static void Start(string exe,string args) {
            Process.Start(new ProcessStartInfo(exe,args){WorkingDirectory=Path.GetDirectoryName(exe),UseShellExecute=false});
        }
        public bool OpenPeer() {
            try {
                var dir=PeerPath();
                var exe=Install.Child(dir,Install.Exe(peer));
                string args="";
                if(SourcePath(dir,peer)) {
                    if(!File.Exists(exe)) throw new IOException("Build the desktop component first");
                    if(peer=="server") args="--root \""+source+"\"";
                } else {
                    bool interrupted;
                    using(Install.ForLaunch(dir))
                        interrupted=File.Exists(Install.Child(dir,".desktop/rollback.json"));
                    if(interrupted) {
                        RunHelper(dir,peer,null,null);
                    }
                    // A local switch can be in progress. Never wait on a feed or download.
                    using(Install.ForLaunch(dir)) {
                        Install.Read(dir,peer,true);
                        if(peer=="client" && port>0 && port<=65535) args="--port "+port;
                        Start(exe,args);
                        return true;
                    }
                }
                if(peer=="client" && port>0 && port<=65535) args="--port "+port;
                Start(exe,args);
                return true;
            } catch(Exception ex) {Status(ErrorMessage(ex),true);return false;}
        }
        string ErrorMessage(Exception ex) {
            var missing=ex as FileNotFoundException;
            if(missing!=null && missing.FileName==Catalog.Stable)
                return T("暂未找到正式版更新清单。可继续使用当前版本，或选择 Preview。",
                         "正式版の一覧が見つかりません。現在の版を使うか、Preview を選択してください。",
                         "No Stable catalog found. Keep your current version or select Preview.");
            if(ex is AlphaMigrationException)
                return T("请保留 Alpha 目录，将签名版解压到新目录，并使用新版更新清单。",
                         "Alpha のフォルダーを残し、署名版を別の場所に展開して新しい更新一覧を使ってください。",
                         "Keep Alpha. Extract the signed ZIP to a new folder and use its update list.");
            return ex.Message;
        }
        void Status(string message,bool error=false) {
            status.Text=message;status.ForeColor=error?colors.Error:colors.Ink;
        }
        public Center(string path,string id,Dictionary<string,string> opts) {
            app=id;root=path;peer=id=="client"?"server":"client";
            source=Option(opts,"--source");
            var ui=System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName;
            var selected=Option(opts,"--lang",ui);
            lang=selected=="zh" || selected=="en" ? selected : "ja";
            action=Option(opts,"--action");
            dataDir=Option(opts,"--data-dir");
            if(dataDir!="") dataDir=Program.Local(dataDir);
            int.TryParse(Option(opts,"--port"),out port);
            if(source!="") source=Program.Local(source);
            SetupWindow();
            if(source=="" && !Catalog.Key.unsignedAlpha && File.Exists(Path.Combine(root,Install.Meta)))
                ButtonAt(T("从旧版迁移","旧版から移行","Import old data"),322,13,138,Migrate,Kind.Launch);
            launch=ButtonAt(T("打开 ","開く  ","Open ")+Install.Display(peer),470,13,136,()=>{if(OpenPeer() && !busy) Close();},Kind.Launch,false);
            CaptionButtons();
            componentIds=new[]{peer,app,"rvc-hybrid","vcc","rvc-official"};
            targets.Items.AddRange(new[]{Install.Display(peer),Install.Display(app),"RVC Hybrid","VCC · Legacy","RVC Official"});
            targets.AccessibleName=T("组件","コンポーネント","Component");
            LabelAt(targets.AccessibleName,40,87,208,22,13,true);
            Selector(targets,40,114);
            info=LabelAt("",270,90,404,62,15,true);
            detail=LabelAt("",40,159,360,31,13);
            detail.ForeColor=colors.Muted;
            detail.TextChanged+=delegate{tips.SetToolTip(detail,detail.Text);};
            ButtonAt(T("定位 ","参照  ","Locate ")+Install.Display(peer),408,157,134,Locate,Kind.Link);
            ButtonAt(T("恢复默认位置","既定の場所","Reset path"),548,157,126,()=>{
                if(File.Exists(Remember)) File.Delete(Remember);ready=null;RefreshState();},Kind.Link);

            LoadChannel();
            Selector(channel,40,227);
            channelHint=LabelAt("",270,223,404,42,14);
            channelHint.ForeColor=colors.Muted;
            route.AccessibleName=T("下载方式","接続方法","Download connection");
            route.Items.AddRange(new[]{T("系统代理","システム","System proxy"),T("直连","直接接続","Direct"),T("仅使用代理","プロキシのみ","Proxy only")});
            Selector(route,40,275);
            var network=LabelAt("",270,272,404,42,14);
            network.ForeColor=colors.Muted;
            proxy.BorderStyle=BorderStyle.None;
            proxy.BackColor=colors.Paper;proxy.ForeColor=colors.Ink;
            proxy.AccessibleName=T("代理地址","プロキシアドレス","Proxy address");
            Place(proxy,282,283,378,24,14);
            busyControls.AddRange(new Control[]{targets,route,proxy});
            route.SelectedIndexChanged+=delegate{
                network.Text=route.SelectedIndex==0?
                    T("使用 Windows 的代理设置","Windows のプロキシ設定を使用","Use Windows proxy settings"):
                    T("不通过代理下载","プロキシを使用しない","Download without a proxy");
                network.Visible=proxy.ReadOnly=route.SelectedIndex!=2;
                proxy.Visible=route.SelectedIndex==2;
                proxy.TabStop=!proxy.ReadOnly;
                Invalidate();
            };
            proxy.GotFocus+=delegate{Invalidate();};
            proxy.LostFocus+=delegate{Invalidate();};
            route.SelectedIndex=0;

            notes.AccessibleName=T("更新说明","変更内容","Release notes");
            LabelAt(notes.AccessibleName,40,349,218,34,16,true);
            ButtonAt(T("导入离线包","オフライン ZIP","Import ZIP"),396,349,134,Import,Kind.Link);
            save=ButtonAt(T("另存离线包","ZIP を保存","Save ZIP"),540,349,134,SaveZip,Kind.Link);
            var blank=LabelAt(T("检查更新或导入离线包后，更新说明会显示在这里。","更新の確認または ZIP の読み込み後に、変更内容が表示されます。",
                "Check for updates or import a ZIP to see release notes."),40,391,632,70,14);
            blank.ForeColor=colors.Muted;blank.TextAlign=ContentAlignment.MiddleCenter;
            notes.Multiline=true;notes.ReadOnly=true;notes.ScrollBars=ScrollBars.Vertical;
            notes.BorderStyle=BorderStyle.None;notes.BackColor=colors.Paper;notes.ForeColor=colors.Ink;
            notes.TextChanged+=delegate{notes.Visible=notes.TextLength>0;blank.Visible=notes.TextLength==0;};
            notes.Visible=false;
            Place(notes,40,392,634,70,14);
            progress.Skin=colors;progress.BackColor=colors.Canvas;progress.AccessibleName=T("进度","進捗","Progress");
            Place(progress,20,494,676,6);
            status=LabelAt("",22,505,670,44,14);
            status.BackColor=colors.Canvas;
            status.TextChanged+=delegate{tips.SetToolTip(status,status.Text);};
            check=ButtonAt(T("检查更新","更新の確認","Check updates"),20,556,162,Check,Kind.Primary);
            download=ButtonAt(T("下载","ダウンロード","Download"),192,556,162,Download);
            apply=ButtonAt(T("应用更新","更新を適用","Apply update"),364,556,162,Apply);
            stop=ButtonAt(T("取消操作","中止","Cancel"),536,556,160,()=>{if(cancel!=null)cancel.Cancel();},Kind.Normal,false);
            ScaleWindow(CurrentDpi(),Screen.FromControl(this).WorkingArea);
            ResumeLayout(false);
            targets.SelectedIndex=action=="engines"?EngineIndex():action=="check" || action=="manage"?1:0;
            targets.SelectedIndexChanged+=delegate{
                if(StableFeeds.Enabled)SelectPublisher();
                RefreshState();ShowAvailability();
            };
            FormClosing+=delegate(object sender,FormClosingEventArgs e) {
                if(!busy || e.CloseReason!=CloseReason.UserClosing)return;
                e.Cancel=true;
                closePending=true;
                if(cancel!=null)cancel.Cancel();
                stop.Enabled=false;
                Status(T("操作结束后将关闭窗口…","処理が終わり次第閉じます…","Closing when the operation finishes…"));
            };
            try {
                string settings=Install.Child(Data,"state/downloads.json");
                if(File.Exists(settings)) {
                    var net=Catalog.Json.Deserialize<Network>(File.ReadAllText(settings));
                    route.SelectedIndex=Array.IndexOf(new[]{"system","direct","proxy"},net.mode);
                    proxy.Text=net.proxy;
                    if(route.SelectedIndex<0) throw new InvalidDataException();
                }
                Status(T("仅在你确认后下载。已有程序可随时打开。","確認後にのみ取得します。既存のアプリはそのまま開けます。","Downloads need confirmation. You can keep using installed apps."));
            } catch {
                route.SelectedIndex=2;proxy.Clear();
                Status(T("请确认代理设置","プロキシ設定を確認してください","Check proxy settings"),true);
            }
            RefreshState();
            var readyEvent=Option(opts,"--ready-event");
            if(readyEvent.StartsWith(@"Local\VoiceChanger.CenterReady.",StringComparison.Ordinal))
                Shown+=delegate {
                    // The native launcher can exit while the helper is starting.
                    try {using(var signal=EventWaitHandle.OpenExisting(readyEvent))signal.Set();}
                    catch(WaitHandleCannotBeOpenedException) {}
                    catch(UnauthorizedAccessException) {}
                    catch(IOException) {}
                };
            if(action=="check" && check.Enabled) Shown+=delegate{BeginInvoke((Action)Check);};
        }
        string clientRelease, compatibilityIssue;
        string ClientRelease() {
            var dir=Destination("client");
            if(SourcePath(dir,"client"))return null;
            if(!File.Exists(Path.Combine(dir,Install.Exe("client")))) {
                if(app=="server" && !File.Exists(Remember))return null;
                throw new InvalidDataException("Missing Client");
            }
            var version=Install.Read(dir,"client",false).version;
            Catalog.Compare(version,version);
            return version;
        }
        Item Available(string target) {
            compatibilityIssue=prerequisites=null;
            if(catalog==null)return null;
            if(StableFeeds.Enabled) {
                try {
                    var client=target=="client"?null:StableFeeds.Installed(Destination("client"),"client",
                        app=="client" || File.Exists(Remember));
                    var server=target=="server"?null:StableFeeds.Installed(Destination("server"),"server",
                        app=="server" || File.Exists(Remember));
                    var head=catalog.components[target];
                    var need=StableFeeds.Requires(head,target,client,server);
                    var selected=StableFeeds.Resolve(catalog,target,client,server);
                    if(need!=null) {
                        prerequisites=head.version+T("  需要先更新  ","  の前に更新してください  ","  requires  ")+need;
                        if(selected==null)compatibilityIssue=prerequisites;
                    }
                    return selected;
                } catch(Exception ex) {compatibilityIssue=ErrorMessage(ex);return null;}
            }
            bool match=target=="rvc-hybrid" && catalog.hybridReleases!=null;
            if(match) {
                try {clientRelease=ClientRelease();}
                catch(Exception) {
                    compatibilityIssue=T("无法确认 Client 版本，请检查程序位置。","Client の場所とバージョンを確認してください。","Cannot verify Client version. Check its location.");
                    return null;
                }
            }
            var item=Catalog.Resolve(catalog,target,clientRelease,onlineCatalog && Catalog.HasChannels && Feed==Catalog.Stable);
            if(match && item==null)compatibilityIssue=T("没有兼容的 Hybrid，请先更新 Client。","対応する Hybrid がありません。先に Client を更新してください。","No compatible Hybrid. Update Client first.");
            return item;
        }
        string ReleaseNotes(Item item) {
            if(StableFeeds.Enabled) {
                var lines=new List<string>();
                if(feedStatus!=null)lines.Add(feedStatus);
                if(prerequisites!=null)lines.Add(prerequisites);
                if(catalog!=null && prerequisites==null)lines.Add(catalog.notes.Replace("\r\n","\n").Replace("\n","\r\n"));
                return String.Join("\r\n",lines);
            }
            if(catalog==null)return "";
            if(Target=="rvc-hybrid" && catalog.hybridReleases!=null) {
                if(item==null)return compatibilityIssue??"";
                var head=catalog.components["rvc-hybrid"];
                if(item.version!=head.version)
                    return T("已选择当前通道中兼容的最新版本。","このチャンネルで使える最新のバージョンを選びました。","Selected the newest compatible version on this channel.")+
                        "\r\nHybrid "+item.version+"    /    Client ≥ "+item.minClient;
            }
            return (catalog.notes??"").Replace("\r\n","\n").Replace("\n","\r\n");
        }
        string DowngradeMessage() {
            return T("已安装的版本更新，已阻止降级。","導入済みの版の方が新しいため、変更しません。","Installed version is newer. Downgrade blocked.");
        }
        void RefreshState() {
            foreach(var control in busyControls)control.Enabled=!busy;
            stop.Enabled=busy && cancel!=null && !closePending;
            channel.Enabled=!busy && Catalog.HasChannels;
            channelHint.Text=ChannelDescription();
            check.Enabled=!busy && Feed!="";
            var id=Target;
            var item=Available(id);
            notes.Text=ReleaseNotes(item);
            download.Enabled=check.Enabled && (!onlineCatalog || (item!=null && item.url!=""));
            save.Enabled=!busy && readyId==id && ready!=null && item!=null && item.sha256==readyHash;
            apply.Enabled=save.Enabled && readyDir!=null;
            newerInstalled=false;
            string installed=T("未安装","未導入","Not installed");
            try {
                string dir=Destination(id);
                if(id==app || id==peer) {
                    if(SourcePath(dir,id)) installed=T("源码版","ソース版","Source build");
                    else if(File.Exists(Path.Combine(dir,Install.Meta))) {
                        var receipt=Install.Read(dir,id,false);
                        installed=receipt.version;
                        if(item!=null && (receipt.sequence>item.sequence ||
                           (StableFeeds.Enabled && Catalog.Compare(receipt.version,item.version)>0))) {
                            newerInstalled=true;
                            apply.Enabled=false;
                            if(onlineCatalog)download.Enabled=false;
                        }
                    }
                    else if(File.Exists(Path.Combine(dir,Install.Exe(id)))) installed=T("需要确认","要確認","Unverified");
                } else {
                    var engine=InstalledEngine(id);
                    installed=engine??installed;
                    if((StableFeeds.Enabled || id=="rvc-hybrid") && engine!=null && item!=null && item.minClient!=null &&
                       Catalog.Compare(engine,item.version)>0) {
                        newerInstalled=true;
                        download.Enabled=false;
                    }
                }
                info.Text=T("当前  ","現在  ","Current  ")+installed+"\n"+
                    (catalog!=null && !onlineCatalog?T("离线包  ","オフライン  ","Offline  "):T("发布版  ","配布版  ","Available  "))+
                    (item==null?"—":item.version+"  ·  "+(item.size/1048576d).ToString("0.00")+" MiB");
                detail.Text=compatibilityIssue??(StableFeeds.Enabled && item!=null?
                    "Client ≥ "+item.minClient+"    /    Server ≥ "+item.minServer:
                    item!=null && id=="rvc-hybrid" && item.minClient!=null?
                    (clientRelease==null?T("未核实本机 Client","Client 未確認","Client unverified"):"Client "+clientRelease)+
                    "    ·    Hybrid "+item.version+"    /    Client ≥ "+item.minClient:dir);
            } catch(Exception ex){
                detail.Text=ErrorMessage(ex);info.Text=T("需要修复","修復が必要","Repair required");
                if(ex is AlphaMigrationException || StableFeeds.Enabled)apply.Enabled=download.Enabled=false;
            }
        }
        void Migrate() {
            var name=Install.Display(app);
            using(var dialog=new FolderBrowserDialog{ShowNewFolderButton=false,
                Description=T("关闭新旧程序和服务，选择旧版目录","新旧のアプリとサービスを閉じ、旧版のフォルダーを選択","Close both apps and services. Select your old folder")+" ("+name+")"}) {
                if(dialog.ShowDialog(this)!=DialogResult.OK)return;
                var from=dialog.SelectedPath;
                if(!Confirm(name+"\n"+from+"\n→ "+root+"\n\n"+
                    T("仅从你信任的旧版复制缺少的配置或模型槽。不会覆盖已有数据。继续？",
                      "信頼できる旧版から未導入の設定やモデルだけをコピーします。既存のデータは上書きしません。続けますか？",
                      "Copy missing preferences or model slots only from your own trusted installation? Existing data will be kept.")))return;
                Run(async delegate {
                    var token=cancel.Token;
                    Status(T("正在复制…","コピー中…","Copying…"));
                    var counts=await Task.Run(()=>Migration.Import(from,root,app,token));
                    Status(name+T("  已导入 ","  移行済み ","  Imported ")+counts[0]+
                        T("  已跳过（已存在或无法复制） ","  スキップ（既存またはコピー不可） ","  Skipped (existing or unavailable) ")+counts[1]);
                },true);
            }
        }
        void Locate() {
            using(var dialog=new OpenFileDialog{Filter=Install.Display(peer)+"|"+Install.Exe(peer)}) {
                if(dialog.ShowDialog(this)!=DialogResult.OK)return;
                string exe=Program.Local(dialog.FileName);
                if(!String.Equals(Path.GetFileName(exe),Install.Exe(peer),StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Unexpected executable");
                var dir=Path.GetDirectoryName(exe);
                if(!SourcePath(dir,peer))Install.Read(dir,peer,true);
                Install.Text(Remember,exe);ready=null;RefreshState();
                Status(T("已保存程序位置","場所を保存しました","Location saved"));
            }
        }
        Network Settings() {return new Network{mode=new[]{"system","direct","proxy"}[route.SelectedIndex],proxy=proxy.Text.Trim()};}
        void ClearCatalog() {
            snapshots.Clear();feedStatus=null;
            catalog=null;raw=null;ready=null;onlineCatalog=false;
            notes.Clear();progress.Value=0;
        }
        void SelectPublisher() {
            var publisher=StableFeeds.Owner(Target);
            StableFeeds.Snapshot snapshot;
            feedStatus=null;
            if(!snapshots.TryGetValue(publisher,out snapshot)) {
                catalog=null;raw=null;
                return;
            }
            catalog=snapshot.Index;raw=snapshot.Bytes;
            if(snapshot.Error!=null)feedStatus=(catalog==null?
                T("无法检查更新","確認できません","Check failed"):
                T("连接失败，使用已验证的缓存","接続できないため検証済みの一覧を使用","Offline, using verified cache"))+
                " · "+publisher+" · "+snapshot.Error;
        }
        void SaveCatalog(byte[] bytes,bool online) {
            if(StableFeeds.Enabled) {
                var publisher=StableFeeds.Owner(Target);
                var signed=StableFeeds.Accept(root,publisher,bytes);
                ClearCatalog();
                snapshots[publisher]=new StableFeeds.Snapshot{Index=signed,Bytes=bytes};
                onlineCatalog=online;
                SelectPublisher();RefreshState();
                return;
            }
            var index=Catalog.Parse(bytes);
            if(online && Feed==Catalog.Stable && Catalog.HasChannels && index.components.Values.Any(x=>x.version.Contains("-")))
                throw new InvalidDataException(T("Stable 清单含预览版，已拒绝。","プレビュー版を含む Stable の一覧は使えません。","Rejected a Stable catalog containing prereleases."));
            string file=Install.Child(root,".desktop/last-index.json");
            if(File.Exists(file)) {
                var previous=Catalog.Parse(Catalog.Manifest(file));
                if(previous.sequence>index.sequence)
                    throw new InvalidDataException(T("更新清单早于上次检查的版本，已阻止降级。","以前の一覧より古いため、ダウングレードを中止しました。","This catalog is older than the last verified one. Downgrade blocked."));
                if(previous.schema==2) {
                    if(previous.hybridReleases!=null) {
                        if(index.hybridReleases==null)throw new InvalidDataException("Missing compatibility history");
                        foreach(var row in previous.hybridReleases) {
                            var same=index.hybridReleases.FirstOrDefault(x=>x.version==row.version || x.sequence==row.sequence);
                            if(same==null || same.sequence!=row.sequence || same.version!=row.version ||
                               same.sha256!=row.sha256 || same.minClient!=row.minClient)
                                throw new InvalidDataException("Conflicting Hybrid compatibility history");
                        }
                    }
                    foreach(var pair in previous.components) {
                        Item next;
                        if(!index.components.TryGetValue(pair.Key,out next))continue;
                        var old=pair.Value;
                        if(next.sequence<old.sequence || (next.sequence==old.sequence &&
                           (next.sha256!=old.sha256 || next.version!=old.version)))
                            throw new InvalidDataException("Stale or conflicting component: "+pair.Key);
                    }
                }
            }
            Install.Write(file,bytes);
            ready=null;
            catalog=index;raw=bytes;onlineCatalog=online;
            RefreshState();
        }
        async Task Inspect() {
            ClearCatalog();
            RefreshState();
            if(Feed=="")throw new IOException(ChannelDescription());
            using(var data=new MemoryStream()) {
                Status(T("正在检查更新…","更新を確認しています…","Checking for updates…"));
                progress.Value=-1;
                string feed=Feed;
                var network=Settings();
                var token=cancel.Token;
                if(StableFeeds.Enabled) {
                    var publishers=StableFeeds.Publishers;
                    var results=await Task.WhenAll(publishers.Select(p=>StableFeeds.Inspect(root,p,network,token)));
                    token.ThrowIfCancellationRequested();
                    for(int i=0;i<publishers.Length;i++)snapshots.Add(publishers[i],results[i]);
                    onlineCatalog=true;
                    SelectPublisher();RefreshState();
                    return;
                }
                await Task.Run(()=>Catalog.Fetch(feed,data,2097152,network,token,n=>{}),token);
                cancel.Token.ThrowIfCancellationRequested();
                SaveCatalog(data.ToArray(),true);
            }
        }
        void ShowAvailability() {
            if(feedStatus!=null){Status(feedStatus,catalog==null);return;}
            if(StableFeeds.Enabled && catalog==null){
                Status(T("请检查更新或导入离线包","更新の確認または ZIP を読み込んでください","Check for updates or import a ZIP."));
                return;
            }
            if(catalog==null)return;
            if(newerInstalled){Status(DowngradeMessage());return;}
            var item=Available(Target);
            if(prerequisites!=null){Status(prerequisites);return;}
            bool current=false;
            try {
                if(item!=null && (Target==app || Target==peer) && File.Exists(Path.Combine(Destination(Target),Install.Meta))) {
                    var installed=Install.Read(Destination(Target),Target,false);
                    current=installed.sequence==item.sequence;
                }
                if(item!=null && Target!=app && Target!=peer) {
                    var record=InstalledEngineRecord(Target);
                    current=record!=null && record.version==item.version;
                    if(StableFeeds.Enabled && current && record.sha256!=item.sha256) {
                        Status(T("版本号相同，安装包不同。请检查引擎配置后决定是否下载。",
                                 "同じバージョンの別パッケージです。取得前に構成を確認してください。",
                                 "Same version, different package. Check the engine configuration before downloading."));
                        return;
                    }
                }
            } catch(Exception ex) {Status(ErrorMessage(ex),true);return;}
            Status(item==null?(compatibilityIssue??T("此组件尚未发布","配布なし","Component unavailable")):
                current?T("当前已是最新版本","最新バージョンです","Already up to date"):
                !onlineCatalog || item.url==""?T("请选择对应的离线 ZIP。","対応するオフライン ZIP を選んでください。","Select the matching offline ZIP."):
                T("可以下载，应用前请先正常关闭目标程序。","取得できます。適用前に対象のアプリを終了してください。","Available. Close the target normally before applying."));
        }
        void Check() {Run(async delegate {
            await Inspect();
            ShowAvailability();
        });}
        void Download() {Run(async delegate {
            if(!onlineCatalog || Available(Target)==null)await Inspect();
            if(newerInstalled)throw new IOException(DowngradeMessage());
            var item=Available(Target);
            if(item==null && feedStatus!=null)throw new IOException(feedStatus);
            if(compatibilityIssue!=null)throw new IOException(compatibilityIssue);
            if(item==null || item.url=="")throw new IOException(T("没有可下载的版本","取得できるバージョンがありません","No downloadable version"));
            progress.Value=0;
            var warning=Catalog.Key.unsignedAlpha ? T("Alpha 未签名，请确认来源。","Alpha は未署名です。配布元を確認してください。","Unsigned Alpha. Verify the source.")+"\n" : "";
            if(StableFeeds.Enabled)
                warning+="Client ≥ "+item.minClient+"    /    Server ≥ "+item.minServer+"\n";
            else if(Target=="rvc-hybrid" && item.minClient!=null)
                warning+=(clientRelease==null?T("未核实本机 Client","Client 未確認","Client unverified"):"Client "+clientRelease)+"    /    Client ≥ "+item.minClient+"\n";
            if(!Confirm(warning+item.name+"   "+item.version+"\n"+item.url+"\n"+item.size+" bytes\nSHA-256  "+item.sha256+
               "\n"+ReleaseNotes(item)+"\n"+T("下载后需手动应用。更新程序前请先退出目标应用。","取得後、対象のアプリを終了して手動で適用してください。","Apply separately after closing the target app."))) {
                Status(T("未下载","取得しませんでした","Download skipped"));return;
            }
            await DownloadPackage(item);
        });}
        async Task DownloadPackage(Item item) {
            var path=Install.Child(root,".desktop/cache/"+item.sha256+".zip");
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            var token=cancel.Token;
            Status(T("正在检查本地安装包…","パッケージを確認中…","Checking cached package…"));
            progress.Value=-1;
            bool cached=await Task.Run(()=>File.Exists(path) && Catalog.Hash(path)==item.sha256,token);
            token.ThrowIfCancellationRequested();
            if(!cached) {
                var tmp=path+".part";
                Install.Plain(tmp);Install.Plain(tmp+".tag");Install.Plain(path+".lock");
                using(File.Open(path+".lock",FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None)) {
                    using(var file=File.Open(tmp,FileMode.OpenOrCreate,FileAccess.Write,FileShare.None)) {
                        string message=T("正在下载","ダウンロード中","Downloading");
                        var network=Settings();
                        progress.Value=0;Status(message+"…");
                        bool reporting=true;
                        IProgress<int> report=new Progress<int>(p=>{
                            if(reporting && !token.IsCancellationRequested) {
                                progress.Value=p;Status(message+"  "+p+"%");
                            }
                        });
                        try {
                            await Task.Run(()=>Catalog.Fetch(item.url,file,item.size,network,token,
                                n=>report.Report((int)(100*n/item.size)),tmp+".tag"),token);
                        } finally {reporting=false;}
                    }
                    token.ThrowIfCancellationRequested();
                    Verifying();
                    await Task.Run(()=>Catalog.Verify(tmp,item),token);
                    token.ThrowIfCancellationRequested();
                    if(File.Exists(path))File.Replace(tmp,path,null);else File.Move(tmp,path);
                    File.Delete(tmp+".tag");
                }
            }
            await Prepare(path);
        }
        void Import() {
            using(var dialog=new OpenFileDialog{Filter=StableFeeds.Enabled?"ZIP + manifest.json|*.zip":"ZIP + desktop.json|*.zip"}) {
                if(dialog.ShowDialog(this)!=DialogResult.OK)return;
                ImportFile(Program.Local(dialog.FileName));
            }
        }
        void ImportFile(string file) {
            var dir=Path.GetDirectoryName(file);
            var named=Install.Child(dir,StableFeeds.Owner(Target)+".json");
            var bytes=Catalog.Manifest(StableFeeds.Enabled && File.Exists(named)?named:
                Install.Child(dir,StableFeeds.Enabled?"manifest.json":"desktop.json"));
            Run(async delegate {
                if(StableFeeds.Enabled) {
                    SaveCatalog(bytes,false);
                    await Prepare(file);
                    return;
                }
                var index=Catalog.Parse(bytes);
                var it=Catalog.Resolve(index,Target,Target=="rvc-hybrid" && index.hybridReleases!=null?ClientRelease():null,false);
                if(it==null)throw new InvalidDataException("No compatible package");
                var token=cancel.Token;
                Verifying();
                await Task.Run(()=>Catalog.Verify(file,it),token);
                token.ThrowIfCancellationRequested();
                SaveCatalog(bytes,false);
                await Prepare(file);
            },true);
        }
        void SaveZip() {
            if(Target!=readyId || ready==null)return;
            using(var dialog=new FolderBrowserDialog()) {
                if(dialog.ShowDialog(this)!=DialogResult.OK)return;
                string dir=Program.Local(dialog.SelectedPath);
                var item=Available(Target);
                var zip=Install.Child(dir,item.name);
                var index=Install.Child(dir,StableFeeds.Enabled?"manifest.json":"desktop.json");
                var bytes=raw;
                var archive=ready;
                Run(async delegate {
                    var token=cancel.Token;
                    Status(T("正在保存离线包…","オフライン用に保存中…","Saving offline package…"));
                    await Task.Run(()=>{
                        Catalog.Verify(archive,item);
                        if(File.Exists(index) && !Catalog.Manifest(index).SequenceEqual(bytes))
                            throw new IOException("Select a new folder for this release.");
                        token.ThrowIfCancellationRequested();
                        if(!File.Exists(index))using(var f=File.Open(index,FileMode.CreateNew,FileAccess.Write))f.Write(bytes,0,bytes.Length);
                        if(!File.Exists(zip))File.Copy(archive,zip);
                        Catalog.Verify(zip,item);
                    },token);
                    Status(zip);
                },true);
            }
        }
        void Verifying() {
            progress.Value=-1;
            Status(T("正在验证安装包…","パッケージを検証中…","Verifying package…"));
        }
        async Task Prepare(string file) {
            if(newerInstalled)throw new IOException(DowngradeMessage());
            var item=Available(Target);
            if(item==null)throw new IOException(compatibilityIssue??"Component unavailable");
            Verifying();
            var token=cancel.Token;
            await Task.Run(()=>Catalog.Verify(file,item),token);
            token.ThrowIfCancellationRequested();
            if(StableFeeds.Enabled) {
                StableFeeds.Accept(root,StableFeeds.Owner(Target),raw);
                if(Available(Target)!=item)throw new IOException("Compatibility changed. Select the package again.");
            }
            if(Target=="vcc" || Target=="rvc-official" || Target=="rvc-hybrid") {
                if(StableFeeds.Enabled) {
                    var installed=InstalledEngine(Target);
                    if(installed!=null && Catalog.Compare(installed,item.version)>0)
                        throw new IOException(DowngradeMessage());
                }
                var folder=Destination(Target);
                var dest=await Task.Run(()=>{
                    Directory.CreateDirectory(folder);
                    var output=Install.Child(folder,item.name);
                    if(File.Exists(output) && Catalog.Hash(output)!=item.sha256)
                        output=Install.Child(folder,Path.GetFileNameWithoutExtension(item.name)+"-"+item.sha256.Substring(0,12)+".zip");
                    token.ThrowIfCancellationRequested();
                    if(!File.Exists(output))Install.Write(output,File.ReadAllBytes(file));
                    Catalog.Verify(output,item);
                    return output;
                },token);
                ready=dest;readyId=Target;readyDir=null;readyHash=item.sha256;
                Status(T("引擎包已就绪，请在服务端组件页选择此文件并安装。","サーバーのコンポーネント画面でこのファイルを選択してください。","Choose this file on the Server components page to install.")+"\n"+dest);
                return;
            }
            ready=file;readyId=Target;readyDir=null;readyHash=item.sha256;
            RefreshState();
            string target=Destination(Target);
            if(SourcePath(target,Target))throw new IOException(T("源码目录请使用构建脚本更新。","ソース版はビルドスクリプトで更新してください。","Rebuild the source checkout to update."));
            if(File.Exists(Install.Child(target,Install.Exe(Target))) && !File.Exists(Install.Child(target,Install.Meta))) {
                if(Target==app)throw new IOException("Extract a fresh copy to a new folder.");
                var fresh=Install.Child(root,Install.Display(peer)+"-"+Guid.NewGuid().ToString("N").Substring(0,8));
                if(!Confirm(T("原目录缺少清单。保留原目录，另装到","元のフォルダーを残し、新しい場所に導入します","Missing receipt. Keep the original and install separately in")+"\n"+fresh))return;
                target=fresh;
            }
            readyIndex=Install.Child(root,".desktop/cache/"+item.sha256+".json");
            Install.Write(readyIndex,raw);
            readyDir=target;
            RefreshState();
            Status(T("已验证。请关闭目标程序及其服务，然后应用更新。","検証済み。対象のアプリとサービスを閉じてから適用してください。","Verified. Close the target app and its service, then apply.")+"\n"+target);
        }
        bool Confirm(string message) {
            return MessageBox.Show(this,message,Text,MessageBoxButtons.OKCancel,MessageBoxIcon.Information,MessageBoxDefaultButton.Button2)==DialogResult.OK;
        }
        static void RunHelper(string dir,string id,string index,string file,string peerDir=null) {
            var helper=Program.Helper(dir);
            var folder=Path.GetDirectoryName(helper);
            var args="--action "+(file==null?"recover":"apply")+" --app "+id+" --root \""+dir+"\"";
            if(file!=null)args+=" --index \""+index+"\" --archive \""+file+"\"";
            if(peerDir!=null)args+=" --peer \""+peerDir+"\"";
            using(var p=Process.Start(new ProcessStartInfo(helper,args){WorkingDirectory=folder,UseShellExecute=false,CreateNoWindow=true,RedirectStandardError=true})) {
                string message=p.StandardError.ReadToEnd().Trim();
                p.WaitForExit();
                if(p.ExitCode!=0)throw new IOException(message.Length==0?"Cannot apply. Close the target and Host, then verify the package and version.":message);
            }
        }
        void Apply() {
            var id=Target;
            if(id!=readyId || ready==null || readyDir==null)return;
            var dir=readyDir;
            string peerDir=null;
            if(StableFeeds.Enabled) {
                StableFeeds.Accept(root,StableFeeds.Owner(id),raw);
                var selected=Available(id);
                if(selected==null || selected.sha256!=readyHash)
                    throw new InvalidDataException("Compatibility changed. Select the package again.");
                peerDir=Destination(id=="server"?"client":"server");
            } else {
                var latest=Catalog.Parse(Catalog.Manifest(Install.Child(root,".desktop/last-index.json")));
                if(latest.components[id].sequence!=catalog.components[id].sequence || latest.components[id].sha256!=readyHash)
                    throw new InvalidDataException("The available version changed. Select the package again.");
            }
            if(SourcePath(dir,id))return;
            if(!Confirm(T("应用到以下目录？","次の場所に適用しますか？","Apply to this folder?")+"\n"+dir))return;
            Run(async delegate{
                Status(T("正在应用更新，请稍候…","更新を適用しています…","Applying update…"));
                cancel.Dispose();cancel=null;stop.Enabled=false;
                await Task.Run(()=>RunHelper(dir,id,readyIndex,ready,peerDir));
                ready=null;
                if(id==peer && !String.Equals(dir,PeerPath(),StringComparison.OrdinalIgnoreCase))
                    Install.Text(Remember,Path.Combine(dir,Install.Exe(id)));
                if(id==peer && source=="" && !File.Exists(Install.Child(dir,".desktop/peer.txt")))
                    Install.Text(Install.Child(dir,".desktop/peer.txt"),Path.Combine(root,Install.Exe(app)));
                Status(T("完成。可打开程序。","完了しました。起動できます。","Done. You can now open the app."));
            });
        }
        async void Run(Func<Task> work,bool localCopy=false) {
            if(busy)return;
            cancel=new CancellationTokenSource();
            if(!localCopy)cancel.CancelAfter(TimeSpan.FromMinutes(5));
            busy=true;RefreshState();progress.Value=-1;
            Status(T("正在处理…","処理中…","Working…"));
            try {await work();if(progress.Value<0)progress.Value=100;}
            catch(Exception ex) {progress.Value=0;Status(cancel!=null && cancel.IsCancellationRequested?T("已取消或超时","中止またはタイムアウト","Cancelled or timed out"):ErrorMessage(ex),true);}
            finally {
                if(cancel!=null)cancel.Dispose();
                cancel=null;busy=false;
                if(closePending)BeginInvoke((Action)Close);
                else RefreshState();
            }
        }
    }
}
