// Test executable only. Trust the one ephemeral loopback fixture certificate.
using System;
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
    static int Main(string[] args) {
        try { return Run(args); }
        catch(Exception ex) { Console.Error.WriteLine(ex); return 1; }
    }
    static int Run(string[] args) {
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
