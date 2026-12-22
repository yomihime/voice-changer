// Test executable only. Trust the one ephemeral loopback fixture certificate.
using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using VoiceChanger;

class CenterTransfer {
    static void Fetch(string url, Stream output, long size, Network network, CancellationTokenSource cts, bool interrupt) {
        var method=typeof(Network).Assembly.GetType("VoiceChanger.Catalog").GetMethod("Fetch");
        Action<long> report=n=>{if(interrupt)cts.Cancel();};
        var task=(Task)method.Invoke(null,new object[]{url,output,size,network,cts.Token,report, Path.GetFullPath("part.tag")});
        task.GetAwaiter().GetResult();
    }
    [STAThread] static int Main(string[] args) {
        try { return Run(args); }
        catch(Exception ex) { Console.Error.WriteLine(ex); return 1; }
    }
    static int Run(string[] args) {
        if(args[0]=="--resolve") {
            var type=typeof(Network).Assembly.GetType("VoiceChanger.Catalog");
            var data=type.GetMethod("Parse").Invoke(null,new object[]{File.ReadAllBytes("desktop.json")});
            var resolved=(Item)type.GetMethod("Resolve").Invoke(null,new object[]{data,"rvc-hybrid",
                args[1]=="standalone"?null:args[1],args[2]=="stable"});
            Console.WriteLine(resolved==null?"none":resolved.version);
            return 0;
        }
        if(args[0]=="--layout" || args[0]=="--channel") {
            Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
            Application.ThreadException+=(sender,e)=>{Console.Error.WriteLine(e.Exception);Environment.Exit(2);};
            var center=typeof(Network).Assembly.GetType("VoiceChanger.Center");
            var options=new Dictionary<string,string>{{"--action","manage"},{"--lang",args[1]}};
            using(var form=(Form)Activator.CreateInstance(center,Directory.GetCurrentDirectory(),args[2],options)) {
                const BindingFlags flags=BindingFlags.Instance|BindingFlags.NonPublic;
                Func<string,Control> field=name=>(Control)center.GetField(name,flags).GetValue(form);
                if(args[0]=="--layout") {
                    var version=System.Diagnostics.FileVersionInfo.GetVersionInfo(center.Assembly.Location);
                    if(version.FileDescription!="Voice Changer Update" || version.ProductName!="Voice Changer" ||
                       version.ProductVersion!="0.0.0-local" || form.Icon==null || form.Icon.Handle==IntPtr.Zero)
                        throw new InvalidDataException("Missing updater identity or window icon");
                    if(form.FormBorderStyle!=FormBorderStyle.None || field("apply").Enabled || !field("launch").Enabled)return 3;
                    var route=(ComboBox)field("route");
                    var proxy=(TextBox)field("proxy");
                    var scale=center.GetMethod("ScaleWindow",flags);
                    // Exercise the first-frame gate without showing a window on the user's desktop.
                    if(form.Opacity!=0)return 8;
                    bool ready=false;
                    form.Shown+=delegate{ready=form.Opacity==1;};
                    center.GetMethod("OnShown",flags).Invoke(form,new object[]{EventArgs.Empty});
                    if(!ready)return 9;
                    var painted=new HashSet<Control>();
                    foreach(Control c in form.Controls)
                        if(c is ComboBox)c.Paint+=(sender,e)=>painted.Add((Control)sender);
                    foreach(int dpi in new[]{96,96,120,144,192,192,96}) {
                        var area=Screen.PrimaryScreen.WorkingArea;
                        if(dpi==192)area.Height=Math.Min(768,area.Height);
                        scale.Invoke(form,new object[]{dpi,area});
                        if(form.Width>area.Width || form.Height>area.Height)return 4;
                        route.SelectedIndex=2;
                        if(proxy.ReadOnly || !proxy.TabStop)return 5;
                        foreach(Control c in form.Controls) {
                            var handle=c.Handle;
                            if(!form.ClientRectangle.Contains(c.Bounds) || c.Font.Height<=0)return 6;
                        }
                        painted.Clear();
                        using(var image=new System.Drawing.Bitmap(form.Width,form.Height))
                            form.DrawToBitmap(image,form.ClientRectangle);
                        if(!painted.Contains(route) || !painted.Contains(field("targets")) ||
                           !painted.Contains(field("channel")))return 10;
                        route.SelectedIndex=1;
                        if(!proxy.ReadOnly || proxy.TabStop)return 7;
                    }
                    // Exercise cancellation and the delayed close without showing a window.
                    var meter=field("progress");
                    var value=meter.GetType().GetProperty("Value");
                    var pending=new TaskCompletionSource<bool>();
                    center.GetMethod("Run",flags).Invoke(form,new object[]{
                        new Func<Task>(()=>pending.Task),false});
                    if((int)value.GetValue(meter)!=-1 || meter.AccessibleDescription.Contains("%"))return 11;
                    value.SetValue(meter,42);
                    if(meter.AccessibleDescription!="42%")return 12;
                    var cts=(CancellationTokenSource)center.GetField("cancel",flags).GetValue(form);
                    form.Close();
                    if(!cts.IsCancellationRequested || form.IsDisposed || field("stop").Enabled)return 13;
                    pending.SetCanceled();
                    for(int i=0;i<100 && !form.IsDisposed;i++){Application.DoEvents();Thread.Sleep(2);}
                    if(!form.IsDisposed)return 14;
                    return 0;
                }
                var channel=(ComboBox)field("channel");
                Action<Action> run=operation=>{
                    using(var loop=new ApplicationContext())
                    using(var untilDone=new System.Windows.Forms.Timer{Interval=10}) {
                        bool started=false;
                        untilDone.Tick+=delegate {
                            if(!started){started=true;operation();}
                            if(!(bool)center.GetField("busy",flags).GetValue(form))loop.ExitThread();
                        };
                        untilDone.Start();
                        Application.Run(loop);
                    }
                };
                for(int i=3;i<args.Length;i++) {
                    if(args[i]=="--target") {
                        ((ComboBox)field("targets")).SelectedIndex=int.Parse(args[++i]);
                    } else if(args[i]=="--import" || args[i]=="--download") {
                        if(args[i]=="--import")run(()=>center.GetMethod("ImportFile",flags).Invoke(form,new object[]{args[++i]}));
                        else {
                            var id=center.GetProperty("Target",flags).GetValue(form,null);
                            var choice=center.GetMethod("Available",flags).Invoke(form,new object[]{id});
                            Func<Task> fetch=()=>(Task)center.GetMethod("DownloadPackage",flags).Invoke(form,new[]{choice});
                            run(()=>center.GetMethod("Run",flags).Invoke(form,new object[]{fetch,false}));
                        }
                    } else if(args[i]=="--inspect") {
                        string cert64=args[++i];
                        ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
                        ServicePointManager.ServerCertificateValidationCallback=(sender,cert,chain,errors)=>
                            Convert.ToBase64String(cert.GetRawCertData())==cert64;
                        ((ComboBox)field("route")).SelectedIndex=2;
                        field("proxy").Text=args[++i];
                        run(()=>center.GetMethod("Check",flags).Invoke(form,null));
                    } else if(args[i]=="--catalog") {
                        var bytes=File.ReadAllBytes(args[++i]);
                        center.GetMethod("SaveCatalog",flags).Invoke(form,new object[]{bytes,true});
                        center.GetMethod("ShowAvailability",flags).Invoke(form,null);
                    } else channel.SelectedIndex=int.Parse(args[i]);
                }
                Console.OutputEncoding=new System.Text.UTF8Encoding(false);
                Console.WriteLine(new System.Web.Script.Serialization.JavaScriptSerializer().Serialize(new {
                    channel=channel.SelectedIndex,enabled=channel.Enabled,
                    feed=center.GetProperty("Feed",flags).GetValue(form,null),
                    check=field("check").Enabled,download=field("download").Enabled,
                    apply=field("apply").Enabled,save=field("save").Enabled,
                    launch=field("launch").Enabled,status=field("status").Text,
                    notes=field("notes").Text,info=field("info").Text,hint=field("channelHint").Text
                }));
                return form.Visible?1:0;
            }
        }
        if(args[0]=="--engines") {
            var center=typeof(Network).Assembly.GetType("VoiceChanger.Center");
            var options=new Dictionary<string,string>{{"--action","engines"},{"--lang",args[1]}};
            using(var form=(System.Windows.Forms.Form)Activator.CreateInstance(center,Directory.GetCurrentDirectory(),"server",options)) {
                var target=center.GetProperty("Target",BindingFlags.Instance|BindingFlags.NonPublic);
                var selector=(System.Windows.Forms.ComboBox)center.GetField("targets",BindingFlags.Instance|BindingFlags.NonPublic).GetValue(form);
                Console.WriteLine(target.GetValue(form,null));
                for(int i=2;i<selector.Items.Count;i++) {
                    selector.SelectedIndex=i;
                    Console.WriteLine(target.GetValue(form,null));
                }
                return form.Visible?1:0;
            }
        }
        ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
        ServicePointManager.ServerCertificateValidationCallback=(sender,cert,chain,errors)=>
            Convert.ToBase64String(cert.GetRawCertData())==args[0];
        var net=new Network{mode="proxy",proxy=args[1]};
        string root="https://desktop.invalid/";
        using(var file=File.Create("desktop.json"))
            Fetch(root+"desktop.json",file,2097152,net,new CancellationTokenSource(),false);
        var parse=typeof(Network).Assembly.GetType("VoiceChanger.Catalog").GetMethod("Parse");
        var index=(VoiceChanger.Index)parse.Invoke(null,new object[]{File.ReadAllBytes("desktop.json")});
        var item=index.components["client"];
        using(var file=File.Create("client.zip")) {
            long size=item.size;
            var stop=new CancellationTokenSource();
            try {Fetch(item.url,file,size,net,stop,true);}
            catch(Exception) {if(!stop.IsCancellationRequested)throw;}
            if(!stop.IsCancellationRequested || file.Length==0 || file.Length>=size)return 2;
            Fetch(item.url,file,size,net,new CancellationTokenSource(),false);
        }
        try {
            Fetch(root+"redirect",new MemoryStream(),10,net,new CancellationTokenSource(),false);
            return 3;
        } catch(InvalidDataException) {}
        return 0;
    }
}
