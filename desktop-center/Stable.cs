using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;

namespace VoiceChanger {
    // A release build pins this feed in trust.json. Legacy channel preferences and
    // catalogs must never select a different policy in such a build.
    static class StableFeeds {
        const string Main="voice-changer", Client=Main+"-client", Hybrid=Main+"-hybrid";
        internal static readonly string[] Publishers={Main,Client,Hybrid};
        internal static string Feed(string publisher) {
            return "https://raw.githubusercontent.com/yomihime/"+publisher+
                   (publisher==Main?"/master/":"/main/")+"releases/windows-x64/stable.json";
        }
        internal static bool Enabled {get{return Catalog.Key.feed==Feed(Main);}}
        internal static string Owner(string id) {
            switch(id) {
                case "server":case "vcc":case "rvc-official":return Main;
                case "client":return Client;
                case "rvc-hybrid":return Hybrid;
                default:throw new InvalidDataException("Unknown component");
            }
        }
        internal static void Version(string value) {
            if(value==null || value.Contains("-") || Catalog.Compare(value,"1.0.0")<0)
                throw new InvalidDataException("Expected a stable version >= 1.0.0");
        }
        static bool Same(Item left,Item right) {
            return left!=null && right!=null && left.version==right.version && left.sequence==right.sequence &&
                left.publishedAt==right.publishedAt && left.minClient==right.minClient && left.minServer==right.minServer &&
                left.protocol==right.protocol && left.workerABI==right.workerABI && left.runtimeFormat==right.runtimeFormat &&
                left.sha256==right.sha256 && left.size==right.size && left.name==right.name && left.url==right.url;
        }
        static string Name(string id,string version) {
            var prefix=id=="client"?"voice-changer-native":id=="server"?"voice-changer-server-native":id+"-engine";
            var profile=id=="rvc-hybrid"?"-cpu":id=="vcc" || id=="rvc-official"?"-cuda":"";
            return prefix+"-"+version+"-windows-x64"+profile+".zip";
        }
        // JavaScriptSerializer normally coerces strings, booleans and decimals
        // into integer properties. Check the signed wire types before binding.
        static Dictionary<string,object> Fields(object value,string[] text,string[] numbers) {
            var fields=value as Dictionary<string,object>;
            if(fields==null || text.Any(k=>!fields.ContainsKey(k) || !(fields[k] is string)) ||
               numbers.Any(k=>!fields.ContainsKey(k) || !(fields[k] is int || fields[k] is long)))
                throw new InvalidDataException("Malformed Stable manifest");
            return fields;
        }
        internal static void CheckTypes(object value) {
            var root=Fields(value,new[]{"channel","publisher","platform","notes"},new[]{"schema","sequence","publishedAt"});
            if(root.Count!=9 || !root.ContainsKey("components") || !root.ContainsKey("releases") ||
               !(root["components"] is Dictionary<string,object>) || !(root["releases"] is Dictionary<string,object>))
                throw new InvalidDataException("Unexpected Stable manifest fields");
            var heads=(Dictionary<string,object>)root["components"];
            var histories=(Dictionary<string,object>)root["releases"];
            var strings=new[]{"name","url","sha256","version","minClient","minServer"};
            var numbers=new[]{"publishedAt","size","sequence","protocol","workerABI","runtimeFormat"};
            foreach(var pair in histories) {
                var rows=pair.Value as object[];
                if(rows==null || !heads.ContainsKey(pair.Key) ||
                   rows.Concat(new[]{heads[pair.Key]}).Any(row=>Fields(row,strings,numbers).Count!=strings.Length+numbers.Length))
                    throw new InvalidDataException("Unexpected Stable component fields");
            }
        }
        internal static Index Validate(Index index) {
            if(Catalog.Key.unsignedAlpha || index==null || index.schema!=3 || index.platform!="windows-x64" ||
               index.channel!="stable" || !Publishers.Contains(index.publisher) || index.sequence<1 ||
               index.sequence>=9007199254740992L || index.publishedAt<1 || index.publishedAt>32535215999L ||
               String.IsNullOrWhiteSpace(index.notes) ||
               index.notes.Length>1200 || index.hybridReleases!=null || index.releases==null || index.components==null)
                throw new InvalidDataException("Expected a signed Stable manifest (schema 3)");
            var ids=new[]{"server","vcc","rvc-official","client","rvc-hybrid"}.Where(id=>Owner(id)==index.publisher).ToArray();
            if(!new HashSet<string>(ids).SetEquals(index.components.Keys) ||
               !new HashSet<string>(ids).SetEquals(index.releases.Keys))
                throw new InvalidDataException("Invalid publisher component list");
            var tags=new Dictionary<long,string>();
            foreach(var id in ids) {
                var rows=index.releases[id];
                if(rows==null || rows.Length<1 || rows.Length>512 || !Same(rows.Last(),index.components[id]))
                    throw new InvalidDataException("Invalid Stable history: "+id);
                Item last=null;
                foreach(var row in rows) {
                    if(row==null || row.sequence<1 || row.sequence>index.sequence || row.publishedAt<1 ||
                       row.publishedAt>32535215999L || (row.sequence==index.sequence && row.publishedAt!=index.publishedAt) ||
                       row.size<1 || row.size>268435456 || row.protocol!=1 || row.workerABI!=1 || row.runtimeFormat!=2 ||
                       row.name!=Name(id,row.version) ||
                       !Regex.IsMatch(row.sha256??"",@"\A[a-f0-9]{64}\z"))
                        throw new InvalidDataException("Invalid Stable component: "+id);
                    Version(row.version);Version(row.minClient);Version(row.minServer);
                    if(last!=null && (last.sequence>=row.sequence || Catalog.Compare(last.version,row.version)>=0))
                        throw new InvalidDataException("Unordered Stable history: "+id);
                    if((id=="client" && Catalog.Compare(row.version,row.minClient)<0) ||
                       (id=="server" && Catalog.Compare(row.version,row.minServer)<0))
                        throw new InvalidDataException("Invalid component minimum: "+id);
                    if(id=="server")tags.Add(row.sequence,row.version);
                    string tag=row.version;
                    if(index.publisher==Main && !tags.TryGetValue(row.sequence,out tag))
                        throw new InvalidDataException("Unknown Server release for "+id);
                    if(row.url!="https://github.com/yomihime/"+index.publisher+"/releases/download/v"+tag+"/"+row.name)
                        throw new InvalidDataException("Unexpected Stable release URL: "+id);
                    last=row;
                }
            }
            if(index.components[ids[0]].sequence!=index.sequence)
                throw new InvalidDataException("Missing publisher release");
            return index;
        }

        static string Cache(string root,string publisher) {
            return Install.Child(root,".desktop/stable/windows-x64/"+publisher+".json");
        }
        static Index Check(byte[] bytes,string publisher) {
            var index=Catalog.Parse(bytes);
            if(index.publisher!=publisher)throw new InvalidDataException("Wrong publisher: expected "+publisher);
            return index;
        }
        static void CheckHistory(Index old,Index next) {
            if(next.sequence<=old.sequence)
                throw new InvalidDataException("Stale or conflicting Stable manifest: "+old.publisher);
            foreach(var pair in old.releases) {
                var rows=next.releases[pair.Key];
                if(rows.Length<pair.Value.Length || !pair.Value.Zip(rows,Same).All(equal=>equal) ||
                   rows.Skip(pair.Value.Length).Any(row=>row.sequence<=old.sequence))
                    throw new InvalidDataException("Conflicting Stable history: "+pair.Key);
            }
        }
        internal static Index Accept(string root,string publisher,byte[] bytes) {
            var index=Check(bytes,publisher);
            string file=Cache(root,publisher);
            Directory.CreateDirectory(Path.GetDirectoryName(file));
            Install.Plain(file+".lock");
            using(File.Open(file+".lock",FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None)) {
                if(File.Exists(file)) {
                    var previous=Catalog.Manifest(file);
                    if(previous.SequenceEqual(bytes))return index;
                    var old=Check(previous,publisher);
                    if(old.sequence==index.sequence &&
                       Catalog.Json.Deserialize<Envelope>(Encoding.UTF8.GetString(previous)).payload==
                       Catalog.Json.Deserialize<Envelope>(Encoding.UTF8.GetString(bytes)).payload)return index;
                    CheckHistory(old,index);
                }
                Install.Write(file,bytes);
                return index;
            }
        }
        internal sealed class Snapshot {
            internal Index Index;
            internal byte[] Bytes;
            internal string Error;
        }
        internal static async Task<Snapshot> Inspect(string root,string publisher,Network network,CancellationToken token) {
            var result=new Snapshot();
            try {
                using(var stream=new MemoryStream()) {
                    try {
                        await Catalog.Fetch(Feed(publisher),stream,2097152,network,token,n=>{}).ConfigureAwait(false);
                        result.Bytes=stream.ToArray();
                    } catch(Exception ex) {
                        // Only connectivity failures may fall back. Never obscure a
                        // received manifest with a bad signature or a lower sequence.
                        token.ThrowIfCancellationRequested();
                        if(!(ex is System.Net.Http.HttpRequestException || ex is IOException ||
                             ex is OperationCanceledException))throw;
                        var path=Cache(root,publisher);
                        if(!File.Exists(path))throw;
                        result.Bytes=Catalog.Manifest(path);
                        result.Error=ex.Message;
                    }
                }
                token.ThrowIfCancellationRequested();
                result.Index=Accept(root,publisher,result.Bytes);
            } catch(Exception ex) {
                token.ThrowIfCancellationRequested();
                result.Error=ex.Message;
            }
            return result;
        }

        internal static Receipt Installed(string dir,string id,bool required) {
            if(!File.Exists(Install.Child(dir,Install.Meta))) {
                if(required || File.Exists(Install.Child(dir,Install.Exe(id))))
                    throw new InvalidDataException("Cannot verify "+Install.Display(id)+": "+dir);
                return null;
            }
            if(!File.Exists(Install.Child(dir,Install.Exe(id))))
                throw new InvalidDataException("Missing "+Install.Display(id)+": "+dir);
            return Install.Read(dir,id,false);
        }
        // Each confirmed action changes just one component. A missing peer can
        // mean a remote installation. A present but unreadable peer is an error.
        internal static string Requires(Item row,string id,Receipt client,Receipt server) {
            var missing=new List<string>();
            if(id!="client" && client!=null && Catalog.Compare(client.version,row.minClient)<0)
                missing.Add("Client ≥ "+row.minClient);
            if(id!="server" && (server==null?id!="client":Catalog.Compare(server.version,row.minServer)<0))
                missing.Add("Server ≥ "+row.minServer);
            if(id=="client" && server!=null && Catalog.Compare(row.version,server.minClient)<0)
                missing.Add("Client ≥ "+server.minClient);
            if(id=="server" && client!=null && Catalog.Compare(row.version,client.minServer)<0)
                missing.Add("Server ≥ "+client.minServer);
            return missing.Count==0?null:String.Join(" + ",missing);
        }
        internal static Item Resolve(Index index,string id,Receipt client,Receipt server) {
            return index.releases[id].LastOrDefault(row=>Requires(row,id,client,server)==null);
        }
    }
}
