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
            ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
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
                    if(action=="apply") Install.Apply(root,app,Local(opts["--index"]),Local(opts["--archive"]));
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
                var form=new Center(root,app,opts);
                if(action=="open" && form.OpenPeer()) return 0;
                Application.Run(form);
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

    sealed class Center : Form {
        readonly string app,peer,root,source,lang,action,dataDir;
        readonly int port;
        readonly ComboBox targets=new ComboBox(),route=new ComboBox();
        readonly TextBox proxy=new TextBox();
        readonly Label info=new Label(),status=new Label(),detail=new Label();
        readonly ProgressBar progress=new ProgressBar();
        readonly List<Control> busyControls=new List<Control>();
        readonly Button stop,apply,download,check,launch,save;
        CancellationTokenSource cancel;
        Index catalog;
        byte[] raw;
        string ready,readyIndex,readyId,readyDir,readyHash;
        bool busy;
        string T(string zh,string ja,string en) {return lang=="zh"?zh:lang=="ja"?ja:en;}
        static string Option(Dictionary<string,string> opts,string k,string def="") {return opts.ContainsKey(k)?opts[k]:def;}
        string[] componentIds;
        string Target {get{return componentIds[targets.SelectedIndex];}}
        sealed class Registry {
            public Engine current {get;set;}
            public Dictionary<string,Registry> inactive {get;set;}
        }
        sealed class Engine {
            public string engine_id {get;set;}
            public string version {get;set;}
        }
        string InstalledEngine(string id) {
            var data=app=="server" || dataDir!="" || source!="" ? Data : Destination("server");
            var path=Install.Child(data,"state/active.json");
            if(!File.Exists(path)) return null;
            var state=Catalog.Json.Deserialize<Registry>(Encoding.UTF8.GetString(Catalog.Manifest(path)));
            Registry record;
            if(state.current!=null && (state.current.engine_id??"vcc")==id)return state.current.version;
            if(state.inactive!=null && state.inactive.TryGetValue(id,out record) && record.current!=null)
                return record.current.version;
            return null;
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
            } catch(Exception ex) {Status(ex.Message,true);return false;}
        }
        Label LabelAt(string text,int x,int y,int w,int h,float size=10,bool bold=false) {
            var l=new Label{Text=text,Location=new Point(x,y),Size=new Size(w,h),AutoEllipsis=true,
               Font=new Font(Font.FontFamily,size,bold?FontStyle.Bold:FontStyle.Regular),UseMnemonic=false};
            Controls.Add(l);return l;
        }
        Button ButtonAt(string text,int x,int y,int w,Action handler,bool primary=false,bool lockBusy=true) {
            var b=new Button{Text=text,Location=new Point(x,y),Size=new Size(w,38),
                FlatStyle=FlatStyle.Flat,Cursor=Cursors.Hand,BackColor=primary?Color.FromArgb(21,106,141):Color.White,
                ForeColor=primary?Color.White:ForeColor};
            b.FlatAppearance.BorderSize=0;
            b.Click+=delegate{try {handler();} catch(Exception ex) {Status(ex.Message,true);}};
            Controls.Add(b);
            if(lockBusy) busyControls.Add(b);
            return b;
        }
        void Status(string message,bool error=false) {
            status.Text=message;status.ForeColor=error?Color.FromArgb(171,57,39):ForeColor;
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
            Text="Voice Changer   /   "+T("组件中心","コンポーネント","Components");
            AutoScaleDimensions=new SizeF(96,96);AutoScaleMode=AutoScaleMode.Dpi;
            Font=new Font("Segoe UI",10);ForeColor=Color.FromArgb(26,55,78);
            BackColor=Color.FromArgb(241,246,250);ClientSize=new Size(680,486);
            MaximizeBox=false;FormBorderStyle=FormBorderStyle.FixedSingle;StartPosition=FormStartPosition.CenterScreen;
            LabelAt(T("组件与更新","コンポーネントと更新","Components and updates"),24,20,433,40,17,true);
            launch=ButtonAt(T("打开 ","開く  ","Open ")+Install.Display(peer),478,19,176,()=>{if(OpenPeer() && !busy) Close();},true,false);
            if(Catalog.Key.unsignedAlpha)Text+=" · "+T("未签名 Alpha","未署名 Alpha","Unsigned Alpha");
            targets.DropDownStyle=ComboBoxStyle.DropDownList;
            componentIds=new[]{peer,app,"rvc-hybrid","vcc","rvc-official"};
            targets.Items.AddRange(new[]{Install.Display(peer),Install.Display(app),"RVC Hybrid","VCC · Legacy","RVC Official"});
            targets.SetBounds(26,82,204,34);Controls.Add(targets);
            info=LabelAt("",246,82,408,32,11,true);
            detail=LabelAt("",26,124,626,47);
            route.DropDownStyle=ComboBoxStyle.DropDownList;
            route.Items.AddRange(new[]{T("系统代理","システム","System proxy"),T("直连","直接接続","Direct"),T("仅使用代理","プロキシのみ","Proxy only")});
            route.SetBounds(26,181,204,34);proxy.SetBounds(246,181,408,34);
            Controls.AddRange(new Control[]{route,proxy});
            busyControls.AddRange(new Control[]{targets,route,proxy});
            route.SelectedIndexChanged+=delegate{proxy.ReadOnly=route.SelectedIndex!=2;};
            route.SelectedIndex=0;
            check=ButtonAt(T("检查更新","更新の確認","Check updates"),26,234,146,Check);
            download=ButtonAt(T("下载","ダウンロード","Download"),182,234,146,Download,true);
            ButtonAt(T("导入离线包","オフライン ZIP","Import ZIP"),338,234,146,Import);
            apply=ButtonAt(T("应用更新","更新を適用","Apply update"),494,234,160,Apply,true);
            ButtonAt(T("定位现有程序","既存のアプリ","Locate peer"),26,286,146,Locate);
            ButtonAt(T("恢复默认位置","既定の場所","Reset path"),182,286,146,()=>{
                if(File.Exists(Remember)) File.Delete(Remember);ready=null;RefreshState();});
            save=ButtonAt(T("另存离线包","ZIP を保存","Save ZIP"),338,286,146,SaveZip);
            stop=ButtonAt(T("取消下载","取得を中止","Cancel transfer"),494,286,160,()=>{if(cancel!=null)cancel.Cancel();},false,false);
            progress.SetBounds(26,346,628,5);Controls.Add(progress);
            status=LabelAt("",26,364,628,102);
            targets.SelectedIndex=action=="engines"?EngineIndex():action=="check" || action=="manage"?1:0;
            targets.SelectedIndexChanged+=delegate{RefreshState();};
            FormClosing+=delegate(object sender,FormClosingEventArgs e) {
                if(busy){if(cancel!=null)cancel.Cancel();e.Cancel=true;}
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
            if(action=="check") Shown+=delegate{Check();};
        }
        Item Available(string target) {
            Item value;
            return catalog!=null && catalog.components.TryGetValue(target,out value)?value:null;
        }
        void RefreshState() {
            foreach(var control in busyControls)control.Enabled=!busy;
            stop.Enabled=busy && cancel!=null;
            var id=Target;
            var item=Available(id);
            download.Enabled=!busy && (item==null || item.url!="");
            save.Enabled=!busy && readyId==id && ready!=null;
            apply.Enabled=save.Enabled && readyDir!=null;
            string installed=T("未安装","未導入","Not installed");
            try {
                string dir=Destination(id);
                if(id==app || id==peer) {
                    if(SourcePath(dir,id)) installed=T("源码版","ソース版","Source build");
                    else if(File.Exists(Path.Combine(dir,Install.Meta))) installed=Install.Read(dir,id,false).version;
                    else if(File.Exists(Path.Combine(dir,Install.Exe(id)))) installed=T("需要确认","要確認","Unverified");
                } else installed=InstalledEngine(id)??installed;
                info.Text=installed+(item==null?"":"   →   "+item.version+"  ·  "+(item.size/1048576d).ToString("0.00")+" MiB");
                detail.Text=dir;
            } catch(Exception ex){detail.Text=ex.Message;info.Text=T("需要修复","修復が必要","Repair required");}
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
        void SaveCatalog(byte[] bytes) {
            var index=Catalog.Parse(bytes);
            string file=Install.Child(root,".desktop/last-index.json");
            if(File.Exists(file)) {
                var previous=Catalog.Decode<Index>(Catalog.Manifest(file));
                if(previous.sequence>index.sequence) throw new InvalidDataException("Stale release catalog");
                if(previous.schema==2) {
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
            catalog=index;raw=bytes;RefreshState();
        }
        async Task Inspect() {
            if(Catalog.Key.feed=="")throw new IOException(T("本地构建未配置更新源。请选择与 desktop.json 配套的离线 ZIP。",
                "ローカルビルドです。desktop.json と同梱の ZIP を選択してください。",
                "No release feed in this local build. Import a ZIP alongside desktop.json."));
            using(var data=new MemoryStream()) {
                await Catalog.Fetch(Catalog.Key.feed,data,2097152,Settings(),cancel.Token,n=>{});
                SaveCatalog(data.ToArray());
            }
        }
        void Check() {Run(async delegate {
            await Inspect();
            var item=Available(Target);
            bool current=false;
            if(item!=null && (Target==app || Target==peer) && File.Exists(Path.Combine(Destination(Target),Install.Meta)))
                current=Install.Read(Destination(Target),Target,false).sequence>=item.sequence;
            if(item!=null && Target!=app && Target!=peer)
                current=InstalledEngine(Target)==item.version;
            Status(item==null?T("此组件尚未发布","配布なし","Component unavailable"):
                current?T("当前已是最新版本","最新バージョンです","Already up to date"):
                T("可以下载，应用前请先正常关闭目标程序。","取得できます。適用前に対象のアプリを終了してください。","Available. Close the target normally before applying.")+"\n"+catalog.notes);
        });}
        void Download() {Run(async delegate {
            if(Available(Target)==null)await Inspect();
            var item=Available(Target);
            if(item==null || item.url=="")throw new IOException(T("没有可下载的版本","取得できるバージョンがありません","No downloadable version"));
            var warning=Catalog.Key.unsignedAlpha ? T("Alpha 未签名，请确认来源。","Alpha は未署名です。配布元を確認してください。","Unsigned Alpha. Verify the source.")+"\n" : "";
            if(!Confirm(warning+item.name+"   "+item.version+"\n"+item.url+"\n"+item.size+" bytes\nSHA-256  "+item.sha256+
               "\n"+catalog.notes+"\n"+T("下载后需手动应用。更新程序前请先退出目标应用。","取得後、対象のアプリを終了して手動で適用してください。","Apply separately after closing the target app."))) {
                Status(T("未下载","取得しませんでした","Download skipped"));return;
            }
            var path=Install.Child(root,".desktop/cache/"+item.sha256+".zip");
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            var token=cancel.Token;
            var progressUI=new Progress<int>(p=>{if(busy)progress.Value=p;}) as IProgress<int>;
            if(!File.Exists(path) || Catalog.Hash(path)!=item.sha256) {
                var tmp=path+".part";
                Install.Plain(tmp);Install.Plain(tmp+".tag");
                using(File.Open(path+".lock",FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None)) {
                    using(var file=File.Open(tmp,FileMode.OpenOrCreate,FileAccess.Write,FileShare.None)) {
                        await Catalog.Fetch(item.url,file,item.size,Settings(),token,n=>progressUI.Report((int)(100*n/item.size)),tmp+".tag");
                    }
                    token.ThrowIfCancellationRequested();
                    Catalog.Verify(tmp,item);
                    if(File.Exists(path))File.Replace(tmp,path,null);else File.Move(tmp,path);
                    File.Delete(tmp+".tag");
                }
            }
            Prepare(path);
        });}
        void Import() {
            using(var dialog=new OpenFileDialog{Filter="ZIP + desktop.json|*.zip"}) {
                if(dialog.ShowDialog(this)!=DialogResult.OK)return;
                var file=Program.Local(dialog.FileName);
                var bytes=Catalog.Manifest(Path.Combine(Path.GetDirectoryName(file),"desktop.json"));
                var index=Catalog.Parse(bytes);
                Item it;
                if(!index.components.TryGetValue(Target,out it))throw new InvalidDataException("Component unavailable");
                Catalog.Verify(file,it);
                SaveCatalog(bytes);
                Prepare(file);
            }
        }
        void SaveZip() {
            if(Target!=readyId || ready==null)return;
            using(var dialog=new FolderBrowserDialog()) {
                if(dialog.ShowDialog(this)!=DialogResult.OK)return;
                string dir=Program.Local(dialog.SelectedPath);
                var item=Available(Target);
                var zip=Install.Child(dir,item.name);
                var index=Install.Child(dir,"desktop.json");
                Catalog.Verify(ready,item);
                if(File.Exists(index) && !Catalog.Manifest(index).SequenceEqual(raw))
                    throw new IOException("Select a new folder for this release.");
                if(!File.Exists(index))using(var f=File.Open(index,FileMode.CreateNew,FileAccess.Write))f.Write(raw,0,raw.Length);
                if(!File.Exists(zip))File.Copy(ready,zip);
                Catalog.Verify(zip,item);
                Status(zip);
            }
        }
        void Prepare(string file) {
            var item=Available(Target);
            Catalog.Verify(file,item);
            if(Target=="vcc" || Target=="rvc-official" || Target=="rvc-hybrid") {
                var folder=Destination(Target);
                Directory.CreateDirectory(folder);
                var dest=Install.Child(folder,item.name);
                if(File.Exists(dest) && Catalog.Hash(dest)!=item.sha256)
                    dest=Install.Child(folder,Path.GetFileNameWithoutExtension(item.name)+"-"+item.sha256.Substring(0,12)+".zip");
                if(!File.Exists(dest))Install.Write(dest,File.ReadAllBytes(file));
                Catalog.Verify(dest,item);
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
        static void RunHelper(string dir,string id,string index,string file) {
            var helper=Program.Helper(dir);
            var folder=Path.GetDirectoryName(helper);
            var args="--action "+(file==null?"recover":"apply")+" --app "+id+" --root \""+dir+"\"";
            if(file!=null)args+=" --index \""+index+"\" --archive \""+file+"\"";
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
            var latest=Catalog.Parse(Catalog.Manifest(Install.Child(root,".desktop/last-index.json")));
            if(latest.components[id].sequence!=catalog.components[id].sequence || latest.components[id].sha256!=readyHash)
                throw new InvalidDataException("The available version changed. Select the package again.");
            if(SourcePath(dir,id))return;
            if(!Confirm(T("应用到以下目录？","次の場所に適用しますか？","Apply to this folder?")+"\n"+dir))return;
            Run(async delegate{
                cancel.Dispose();cancel=null;stop.Enabled=false;
                await Task.Run(()=>RunHelper(dir,id,readyIndex,ready));
                ready=null;
                if(id==peer && !String.Equals(dir,PeerPath(),StringComparison.OrdinalIgnoreCase))
                    Install.Text(Remember,Path.Combine(dir,Install.Exe(id)));
                if(id==peer && source=="" && !File.Exists(Install.Child(dir,".desktop/peer.txt")))
                    Install.Text(Install.Child(dir,".desktop/peer.txt"),Path.Combine(root,Install.Exe(app)));
                Status(T("完成。可打开程序。","完了しました。起動できます。","Done. You can now open the app."));
            });
        }
        async void Run(Func<Task> work) {
            if(busy)return;
            cancel=new CancellationTokenSource();cancel.CancelAfter(TimeSpan.FromMinutes(5));
            busy=true;RefreshState();progress.Value=0;
            Status(T("正在处理…","処理中…","Working…"));
            try {await work();progress.Value=100;}
            catch(Exception ex) {Status(cancel!=null && cancel.IsCancellationRequested?T("已取消或超时","中止またはタイムアウト","Cancelled or timed out"):ex.Message,true);}
            finally {if(cancel!=null) cancel.Dispose();cancel=null;busy=false;RefreshState();}
        }
    }
}
