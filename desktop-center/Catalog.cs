using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace VoiceChanger {
    // Signed UTF-8 payloads, independent of the JSON formatting of the envelope.
    public class Envelope { public string payload {get;set;} public string signature {get;set;} }
    public class Trust { public bool unsignedAlpha {get;set;} public string modulus {get;set;} public string exponent {get;set;} public string feed {get;set;} }
    public class Item {
        public long publishedAt {get;set;}
        public string minClient {get;set;}
        public string minServer {get;set;}
        public int workerABI {get;set;}
        public int runtimeFormat {get;set;}
        public long sequence {get;set;}
        public string version {get;set;}
        public int protocol {get;set;}
        public string name {get;set;}
        public string url {get;set;}
        public string sha256 {get;set;}
        public long size {get;set;}
    }
    public class Index {
        public string publisher {get;set;}
        public string channel {get;set;}
        public long publishedAt {get;set;}
        public Dictionary<string,Item[]> releases {get;set;}
        public string notes {get;set;}
        public string platform {get;set;}
        public int schema {get;set;}
        public long sequence {get;set;}
        public Dictionary<string,Item> components {get;set;}
        public Item[] hybridReleases {get;set;}
    }
    public class Receipt {
        public string minClient {get;set;}
        public string minServer {get;set;}
        public string app {get;set;}
        public long sequence {get;set;}
        public string version {get;set;}
        public int protocol {get;set;}
        public Dictionary<string,string> files {get;set;}
    }
    public class Network { public string mode {get;set;} public string proxy {get;set;} }

    sealed class AlphaMigrationException : IOException {
        public AlphaMigrationException() : base("Unsigned Alpha installation or update list. Extract the signed desktop ZIP to a new folder and keep the Alpha folder.") {}
    }

    static class Catalog {
        internal static readonly Trust Key = ReadTrust();
        const string Updates="https://raw.githubusercontent.com/yomihime/voice-changer/updates/";
        const string Suffix="/windows-x64/desktop.json";
        internal const string Stable=Updates+"stable"+Suffix, Preview=Updates+"preview"+Suffix;
        internal static bool HasChannels {
            get {return !Key.unsignedAlpha && (Key.feed==Stable || Key.feed==Preview);}
        }
        internal static JavaScriptSerializer Json { get { return new JavaScriptSerializer { MaxJsonLength=2097152, RecursionLimit=12 }; } }
        static Trust ReadTrust() {
            using (var r=new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream("trust.json")))
                return Json.Deserialize<Trust>(r.ReadToEnd());
        }
        public static string Hash(string path) {
            using (var h=SHA256.Create())
            using (var f=File.OpenRead(path))
                return BitConverter.ToString(h.ComputeHash(f)).Replace("-","").ToLowerInvariant();
        }
        public static byte[] Manifest(string path) {
            Install.Plain(path);
            using(var file=File.OpenRead(path)) {
                if(file.Length>2097152) throw new InvalidDataException("Manifest too large");
                using(var reader=new BinaryReader(file)) return reader.ReadBytes((int)file.Length);
            }
        }
        public static T Decode<T>(byte[] bytes) {
            if (bytes.Length>2097152) throw new InvalidDataException("Manifest too large");
            if(Key.unsignedAlpha) {
                var json=Encoding.UTF8.GetString(bytes);
                var marker=Json.Deserialize<Dictionary<string,object>>(json);
                if(!marker.ContainsKey("unsignedAlpha") || !true.Equals(marker["unsignedAlpha"]) ||
                   marker.ContainsKey("signature") || marker.ContainsKey("payload"))
                    throw new InvalidDataException("Expected an unsigned Alpha manifest");
                return Json.Deserialize<T>(json);
            }
            var text=Encoding.UTF8.GetString(bytes);
            var fields=Json.Deserialize<Dictionary<string,object>>(text);
            if(fields!=null && fields.ContainsKey("unsignedAlpha") && true.Equals(fields["unsignedAlpha"]))
                throw new AlphaMigrationException();
            if(fields==null || fields.Count!=2 || !fields.ContainsKey("payload") || !fields.ContainsKey("signature")
                || !(fields["payload"] is string) || !(fields["signature"] is string))
                throw new InvalidDataException("Expected a signed release manifest");
            var envelope=new Envelope{payload=(string)fields["payload"],signature=(string)fields["signature"]};
            byte[] data=Convert.FromBase64String(envelope.payload);
            var key=new RSAParameters { Modulus=Convert.FromBase64String(Key.modulus), Exponent=Convert.FromBase64String(Key.exponent) };
            using (var rsa=new RSACryptoServiceProvider(new CspParameters(24))) {
                rsa.PersistKeyInCsp=false;
                rsa.ImportParameters(key);
                if (!rsa.VerifyData(data, "SHA256", Convert.FromBase64String(envelope.signature)))
                    throw new InvalidDataException("Invalid release signature");
            }
            string signed=new UTF8Encoding(false,true).GetString(data);
            if(StableFeeds.Enabled && typeof(T)==typeof(Index))
                StableFeeds.CheckTypes(Json.DeserializeObject(signed));
            return Json.Deserialize<T>(signed);
        }
        static int[] Order(string version) {
            var m=Regex.Match(version??"", @"\A(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})(?:-(alpha|beta|rc)(?:\.(0|[1-9][0-9]{0,8}))?)?\z");
            if(!m.Success)throw new InvalidDataException("Invalid compatibility version");
            return new[]{int.Parse(m.Groups[1].Value),int.Parse(m.Groups[2].Value),int.Parse(m.Groups[3].Value),
                Array.IndexOf(new[]{"alpha","beta","rc",""},m.Groups[4].Value),
                m.Groups[5].Success?int.Parse(m.Groups[5].Value):-1};
        }
        public static int Compare(string a,string b) {
            var left=Order(a);var right=Order(b);
            for(int i=0;i<left.Length;i++)if(left[i]!=right[i])return left[i].CompareTo(right[i]);
            return 0;
        }
        public static Item Resolve(Index index,string id,string client,bool stable) {
            Item current;
            if(!index.components.TryGetValue(id,out current))return null;
            if(id!="rvc-hybrid" || index.hybridReleases==null)return current;
            for(int i=index.hybridReleases.Length-1;i>=0;i--) {
                var row=index.hybridReleases[i];
                if(stable && row.version.Contains("-"))continue;
                if(client==null || Compare(client,row.minClient)>=0)return row;
            }
            return null;
        }
        public static Index Parse(byte[] bytes) {
            var index=Decode<Index>(bytes);
            if(StableFeeds.Enabled)return StableFeeds.Validate(index);
            if ((index.schema!=1 && index.schema!=2) || index.sequence<1 || index.platform!="windows-x64" ||
                index.components==null || (index.notes!=null && index.notes.Length>1200))
                throw new InvalidDataException("Incompatible release catalog");
            var entries=new List<KeyValuePair<string,Item>>(index.components);
            if(index.hybridReleases!=null) {
                Item head;
                if(index.schema!=2 || index.hybridReleases.Length<1 || index.hybridReleases.Length>512 ||
                   !index.components.TryGetValue("rvc-hybrid",out head))
                    throw new InvalidDataException("Invalid Hybrid release history");
                Item last=null;
                foreach(var row in index.hybridReleases) {
                    if(row==null)throw new InvalidDataException("Empty Hybrid release");
                    Order(row.minClient);Order(row.version);
                    if(last!=null && (row.sequence<=last.sequence || Compare(row.version,last.version)<=0))
                        throw new InvalidDataException("Conflicting Hybrid release history");
                    entries.Add(new KeyValuePair<string,Item>("rvc-hybrid",row));
                    last=row;
                }
                if(last.version!=head.version || last.sequence!=head.sequence || last.sha256!=head.sha256 ||
                   last.name!=head.name || last.url!=head.url || last.size!=head.size || last.publishedAt!=head.publishedAt)
                    throw new InvalidDataException("Hybrid history does not match catalog");
            }
            foreach (var pair in entries) {
                var item=pair.Value;
                if(index.schema==1)item.sequence=index.sequence;
                if(item.sequence<1 || item.sequence>index.sequence ||
                   !Regex.IsMatch(item.version,@"\A[0-9]+(\.[0-9]+)*(-[a-zA-Z0-9_.-]+)?\z"))
                    throw new InvalidDataException("Invalid component version");
                if (!Regex.IsMatch(pair.Key,@"\A(client|server|vcc|rvc-official|rvc-hybrid)\z") ||
                    !Regex.IsMatch(item.name,@"\A[a-zA-Z0-9][a-zA-Z0-9_.-]*\.zip\z") ||
                    !Regex.IsMatch(item.sha256,@"\A[a-f0-9]{64}\z") ||
                    item.size<1 || item.size>268435456 || item.protocol!=1)
                    throw new InvalidDataException("Unsupported release entry");
                if (item.url!="") Https(item.url);
            }
            return index;
        }
        static Uri Https(string address) {
            var uri=new Uri(address,UriKind.Absolute);
            if (uri.Scheme!="https" || uri.UserInfo!="" || uri.Fragment!="") throw new InvalidDataException("Expected HTTPS");
            return uri;
        }
        static HttpClient Connect(Network config) {
            ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
            var handler=new HttpClientHandler { AllowAutoRedirect=false, UseCookies=false };
            if(config.mode=="direct") handler.UseProxy=false;
            else if(config.mode=="proxy") {
                Uri p;
                if(!Uri.TryCreate(config.proxy,UriKind.Absolute,out p) ||
                    (p.Scheme!="http" && p.Scheme!="https") || p.UserInfo!="" || p.PathAndQuery!="/" || p.Fragment!="" || p.Port<1)
                    throw new InvalidDataException("Invalid proxy");
                handler.Proxy=new WebProxy(p,false);
                handler.UseProxy=true;
            } else if(config.mode!="system") throw new InvalidDataException("Unknown proxy mode");
            return new HttpClient(handler){Timeout=TimeSpan.FromSeconds(25)};
        }
        public static async Task Fetch(string url, Stream dest, long limit, Network config, CancellationToken cancel, Action<long> report, string tagFile=null) {
            var uri=Https(url);
            var origin=uri.Host;
            string etag=tagFile!=null && File.Exists(tagFile)?File.ReadAllText(tagFile):null;
            bool resume=dest.Length>0 && dest.Length<limit && etag!=null && Regex.IsMatch(etag,"^\"[!#-~]{1,254}\"$");
            using (var client=Connect(config)) {
                for (int i=0;i<6;i++) {
                    using (var req=new HttpRequestMessage(HttpMethod.Get,uri)) {
                    req.Headers.Add("Accept-Encoding","identity");
                    if(resume) {
                        req.Headers.Range=new System.Net.Http.Headers.RangeHeaderValue(dest.Length,null);
                        req.Headers.IfRange=new System.Net.Http.Headers.RangeConditionHeaderValue(etag);
                    }
                    using (var res=await client.SendAsync(req,HttpCompletionOption.ResponseHeadersRead,cancel).ConfigureAwait(false)) {
                        int code=(int)res.StatusCode;
                        if (code==301 || code==302 || code==303 || code==307 || code==308) {
                            uri=Https(new Uri(uri,res.Headers.Location).AbsoluteUri);
                            if(uri.Host!=origin && !(origin=="github.com" &&
                                (uri.Host=="release-assets.githubusercontent.com" || uri.Host=="objects.githubusercontent.com")))
                                throw new InvalidDataException("Unexpected download redirect");
                            continue;
                        }
                        var range=res.Content.Headers.ContentRange;
                        var tag=res.Headers.ETag;
                        if(code==206 && resume) {
                            if(range==null || range.Unit!="bytes" || range.From!=dest.Length || range.To!=limit-1 ||
                               range.Length!=limit || tag==null || tag.IsWeak || tag.Tag!=etag) {
                                File.Delete(tagFile);
                                throw new InvalidDataException("Invalid resume range");
                            }
                            dest.Position=dest.Length;
                        } else if(code==200) {
                            dest.SetLength(0);
                            dest.Position=0;
                            if(tagFile!=null) {
                                if(tag!=null && !tag.IsWeak) Install.Text(tagFile,tag.Tag);
                                else File.Delete(tagFile);
                            }
                        } else {
                            if(tagFile!=null && (code==412 || code==416)) File.Delete(tagFile);
                            if(code==404 && HasChannels && url==Stable)
                                throw new FileNotFoundException("Stable catalog unavailable",url);
                            throw new IOException("HTTP " + code + " / " + uri.Host);
                        }
                        if(res.Content.Headers.ContentLength>limit-dest.Position)
                            throw new InvalidDataException("Size mismatch");
                        using (var stream=await res.Content.ReadAsStreamAsync().ConfigureAwait(false))
                        using (cancel.Register(res.Dispose)) {
                            var buffer=new byte[65536];
                            int count;
                            long n=dest.Position;
                            while((count=await stream.ReadAsync(buffer,0,buffer.Length,cancel).ConfigureAwait(false))>0) {
                                cancel.ThrowIfCancellationRequested();
                                if((n+=count)>limit) throw new InvalidDataException("Size mismatch");
                                dest.Write(buffer,0,count);
                                report(n);
                            }
                        }
                        return;
                    }
                    }
                }
            }
            throw new IOException("Too many redirects");
        }
        public static void Verify(string path,Item item) {
            if(new FileInfo(path).Length!=item.size || Hash(path)!=item.sha256)
                throw new InvalidDataException("ZIP size or SHA-256 mismatch");
        }
    }
}
