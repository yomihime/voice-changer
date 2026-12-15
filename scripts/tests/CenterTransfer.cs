// Test executable only. Trust the one ephemeral loopback fixture certificate.
using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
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
