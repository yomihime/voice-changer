using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

namespace VoiceChanger {
    static class Install {
        internal const string Meta="desktop-app.json", Center="update.exe", LegacyCenter="VoiceChangerCenter.exe";
        public static string Exe(string app) {
            if(app=="client") return "VoiceChangerNative.exe";
            if(app=="server") return "VoiceChangerServer.exe";
            throw new InvalidDataException("Unknown desktop component");
        }
        public static string Display(string app) { return app=="client"?"Client":"Server"; }
        public static bool Complete(string root,string app) {
            string[] files=app=="client" ? new[]{"licenses/VoiceChangerNative/THIRD-PARTY-NOTICES.txt"} :
                new[]{"scripts/offline.py","scripts/native-setup.ps1","host/__main__.py","scripts/vcctl.py"};
            return files.Concat(new[]{Exe(app)}).All(f=>File.Exists(Path.Combine(root,f))) &&
                   (File.Exists(Path.Combine(root,Center)) || File.Exists(Path.Combine(root,LegacyCenter)));
        }
        public static void Plain(string path) {
            var info=new FileInfo(Path.GetFullPath(path));
            if ((info.Exists || Directory.Exists(path)) && (File.GetAttributes(path) & FileAttributes.ReparsePoint)!=0)
                throw new IOException("Linked destination");
        }
        public static string Child(string root,string name) {
            if(name.Length==0 || name.IndexOfAny(new[]{'\\',':','\0'})>=0)
                throw new InvalidDataException("Invalid package path");
            Plain(root);
            foreach(var part in name.Split('/')) {
                if(part.Length==0 || part.TrimEnd(' ','.')!=part || part.IndexOfAny(Path.GetInvalidFileNameChars())>=0 ||
                   Regex.IsMatch(part,@"^(con|prn|aux|nul|com\d|lpt\d)(\.|$)",RegexOptions.IgnoreCase))
                    throw new InvalidDataException("Invalid package path");
                root=Path.Combine(root,part);
                Plain(root);
            }
            return root;
        }
        static bool Owned(string name,string app) {
            if(name==Meta || name==Center || name==LegacyCenter || name==Exe(app)) return true;
            if(app=="client") return name.StartsWith("licenses/VoiceChangerNative/",StringComparison.Ordinal);
            return new[]{"_support/","scripts/","host/","third_party/"}.Any(p=>name.StartsWith(p,StringComparison.Ordinal))
               || new[]{"LICENSE","LICENSE-CLA","LICENSE-NOTICE","Native-Notices.txt","StartServer.bat",
                  "StartServerGUI.bat","vcctl.bat","server/requirements/windows-cuda.lock",
                  "server/requirements/windows-hybrid.lock"}.Contains(name);
        }
        public static Receipt Read(string root,string app,bool verify) {
            var r=Catalog.Decode<Receipt>(Catalog.Manifest(Child(root,Meta)));
            if(StableFeeds.Enabled) {
                StableFeeds.Version(r.version);
                StableFeeds.Version(r.minClient);
                StableFeeds.Version(r.minServer);
            }
            if(r.app!=app || r.protocol!=1 || r.sequence<1 || !r.files.ContainsKey(Exe(app)) ||
               r.files.ContainsKey(Center)==r.files.ContainsKey(LegacyCenter))
                throw new InvalidDataException("Incompatible desktop package");
            var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach(var row in r.files) {
                if(!Owned(row.Key,app) || row.Key==Meta || !seen.Add(row.Key))
                    throw new InvalidDataException("Unexpected entry");
                var path=Child(root,row.Key);
                if(verify && Catalog.Hash(path)!=row.Value) throw new InvalidDataException("Repair " + row.Key);
            }
            if(verify && !Complete(root,app)) throw new InvalidDataException("Incomplete package");
            return r;
        }
        public static void Write(string file,byte[] content) {
            Directory.CreateDirectory(Path.GetDirectoryName(file));
            string tmp=Path.Combine(Path.GetDirectoryName(file),Guid.NewGuid().ToString("N")+".tmp");
            using(var stream=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
                stream.Write(content,0,content.Length);
                stream.Flush(true);
            }
            if(File.Exists(file)) File.Replace(tmp,file,null);
            else File.Move(tmp,file);
        }
        public static void Text(string file,string content) { Write(file,Encoding.UTF8.GetBytes(content)); }

        static void Test(string root,string app) {
            var start=new ProcessStartInfo(Child(root,Exe(app)),"--self-test"){
                WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,WindowStyle=ProcessWindowStyle.Hidden};
            using(var process=Process.Start(start)) {
                if(!process.WaitForExit(45000)) {
                    // This process was created here for the hidden probe only.
                    if(!process.HasExited)process.Kill();
                    process.WaitForExit(5000);
                    throw new IOException("Desktop self-test timed out");
                }
                if(process.ExitCode!=0)
                    throw new IOException("Desktop self-test failed");
            }
        }
        static void Extract(string file,string stage) {
            var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            long size=0;
            using(var stream=File.OpenRead(file))
            using(var zip=new ZipArchive(stream,ZipArchiveMode.Read)) {
                if(zip.Entries.Count>12000) throw new InvalidDataException("Too many entries");
                foreach(var entry in zip.Entries) {
                    string name=entry.FullName;
                    if(name=="packages/" || name==".desktop/app.lock") continue;
                    if((size+=entry.Length)>536870912 || !seen.Add(name))
                        throw new InvalidDataException("Invalid package");
                    var target=Child(stage,name);
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    using(var input=entry.Open())
                    using(var output=File.Open(target,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                        input.CopyTo(output);
                }
            }
            seen.Remove(Meta);
            var receipt=Catalog.Decode<Receipt>(Catalog.Manifest(Child(stage,Meta)));
            if(!seen.SetEquals(receipt.files.Keys)) throw new InvalidDataException("Incomplete file list");
        }

        // Keep paths relative to the target, never to a directory supplied by an archive.
        static string Work(string root,string name) { return Child(root,".desktop/"+name); }
        internal static FileStream ForLaunch(string root) {
            var file=Work(root,"app.lock");
            if(!File.Exists(file))return null;
            for(int i=0;;i++) {
                try {return File.Open(file,FileMode.Open,FileAccess.Read,FileShare.Read);}
                catch(IOException) {if(i>=200)throw;Thread.Sleep(100);}
            }
        }
        static FileStream Exclusive(string root,string relative) {
            var file=Child(root,relative);
            Directory.CreateDirectory(Path.GetDirectoryName(file));
            try {return File.Open(file,FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None);}
            catch(IOException) {throw new IOException("Close the application and stop its Host before applying.");}
        }
        static IEnumerable<string> Changes(Receipt old,Receipt next) {
            return next.files.Keys.Concat(old==null ? Enumerable.Empty<string>() : old.files.Keys)
                .Distinct(StringComparer.OrdinalIgnoreCase).Concat(new[]{Meta});
        }
        static void Restore(string root,string app) {
            string journal=Work(root,"rollback.json");
            if(!File.Exists(journal)) return;
            string id=Guid.ParseExact(Catalog.Json.Deserialize<string>(File.ReadAllText(journal)),"N").ToString("N");
            var prev=Work(root,id+"/old");
            var next=Read(Work(root,id+"/new"),app,false);
            var before=Work(root,id+"/previous.json");
            Receipt prior=File.Exists(before)?Catalog.Decode<Receipt>(Catalog.Manifest(before)):null;
            if(prior!=null && (prior.app!=app || prior.files.Keys.Any(n=>!Owned(n,app))))
                throw new InvalidDataException("Invalid backup");
            var existed=new HashSet<string>(Catalog.Json.Deserialize<string[]>(File.ReadAllText(Work(root,id+"/existing.json"))));
            foreach(var name in Changes(prior,next)) {
                var dst=Child(root,name);
                var backup=Child(prev,name);
                if(existed.Contains(name)) {
                    // A previous interrupted restore may have already moved this backup.
                    if(!File.Exists(backup) || (File.Exists(dst) && Catalog.Hash(dst)==Catalog.Hash(backup))) continue;
                    if(File.Exists(dst))File.Replace(backup,dst,null);else File.Move(backup,dst);
                } else if(File.Exists(dst) && (name==Meta || (next.files.ContainsKey(name) &&
                        Catalog.Hash(dst)==next.files[name]))) File.Delete(dst);
            }
            File.Delete(journal);
        }
        public static void Recover(string root,string app) {
            using(Exclusive(root,".desktop/app.lock"))
            using(app=="server"?Exclusive(root,"state/component.lock"):null) Restore(root,app);
        }
        static Item ResolveDesktop(string root,string app,Index index,string peerDir) {
            if(!StableFeeds.Enabled)return index.components[app];
            var peer=app=="client"?"server":"client";
            string remember=Work(root,"peer.txt");
            bool remembered=File.Exists(remember);
            if(remembered) {
                var exe=Program.Local(File.ReadAllText(remember).Trim());
                if(!String.Equals(Path.GetFileName(exe),Exe(peer),StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Invalid peer path");
                peerDir=Path.GetDirectoryName(exe);
            } else {
                var dir=new DirectoryInfo(root);
                var nested=Child(root,Display(peer));
                if(peerDir==null || File.Exists(Child(nested,Exe(peer))) || File.Exists(Child(nested,Meta)))
                    peerDir=nested;
                if(dir.Parent!=null && String.Equals(dir.Name,Display(app),StringComparison.OrdinalIgnoreCase)) {
                    var adjacent=Child(dir.Parent.FullName,Display(peer));
                    if(File.Exists(Child(adjacent,Exe(peer))) || File.Exists(Child(adjacent,Meta)))peerDir=adjacent;
                }
            }
            var other=StableFeeds.Installed(peerDir,peer,remembered);
            var item=StableFeeds.Resolve(index,app,peer=="client"?other:null,peer=="server"?other:null);
            if(item==null)throw new InvalidDataException("No compatible "+Display(app)+" release");
            return item;
        }
        public static void Apply(string root,string app,string indexPath,string archive,string peerDir) {
            byte[] bytes=Catalog.Manifest(indexPath);
            var index=StableFeeds.Enabled?StableFeeds.Accept(root,StableFeeds.Owner(app),bytes):Catalog.Parse(bytes);
            var item=ResolveDesktop(root,app,index,peerDir);
            Catalog.Verify(archive,item);
            string id=Guid.NewGuid().ToString("N");
            string stage=Work(root,id+"/new"), backup=Work(root,id+"/old");
            Directory.CreateDirectory(stage);
            try {
                Extract(archive,stage);
                var next=Read(stage,app,true);
                if(!next.files.ContainsKey(Center) || next.sequence!=item.sequence || next.version!=item.version ||
                   (StableFeeds.Enabled && (next.minClient!=item.minClient || next.minServer!=item.minServer)))
                    throw new InvalidDataException("Release metadata mismatch");
                Test(stage,app);
                using(Exclusive(root,".desktop/app.lock"))
                using(app=="server"?Exclusive(root,"state/component.lock"):null) {
                    Restore(root,app);
                    var prev=File.Exists(Child(root,Meta))?Read(root,app,false):null;
                    if(StableFeeds.Enabled) {
                        StableFeeds.Accept(root,StableFeeds.Owner(app),bytes);
                        if(ResolveDesktop(root,app,index,peerDir)!=item)
                            throw new InvalidDataException("Peer version changed. Check updates again.");
                        if(prev!=null && (Catalog.Compare(prev.version,next.version)>0 ||
                           (prev.version==next.version && prev.sequence!=next.sequence)))
                            throw new InvalidDataException("Stale or conflicting Stable version");
                    }
                    if(prev!=null && next.sequence<prev.sequence) throw new InvalidDataException("Stale update");
                    if(prev!=null && next.sequence==prev.sequence &&
                       (next.version!=prev.version || !next.files.OrderBy(x=>x.Key).SequenceEqual(prev.files.OrderBy(x=>x.Key))))
                        throw new InvalidDataException("Release sequence already used for different files");
                    if(app=="server" && prev!=null && Directory.Exists(Child(root,"_runtime")) &&
                       !prev.files.Where(x=>x.Key.StartsWith("_support/")).OrderBy(x=>x.Key)
                        .SequenceEqual(next.files.Where(x=>x.Key.StartsWith("_support/")).OrderBy(x=>x.Key)))
                        throw new IOException("Host runtime changed. Extract to a new folder and prepare Python there.");
                    var files=Changes(prev,next).ToList();
                    var existing=new List<string>();
                    long space=0;
                    foreach(var name in files) {
                        var target=Child(root,name);
                        if(!File.Exists(target)) continue;
                        if(prev==null || (name!=Meta && !prev.files.ContainsKey(name)))
                            throw new IOException("Destination already contains unmanaged files: " + name);
                        using(var handle=File.Open(target,FileMode.Open,FileAccess.ReadWrite,FileShare.None))
                            space+=handle.Length;
                        existing.Add(name);
                    }
                    var drive=new DriveInfo(Path.GetPathRoot(root));
                    if(drive.AvailableFreeSpace<space+item.size*4+8388608) throw new IOException("Insufficient disk space");
                    foreach(var name in existing) Write(Child(backup,name),File.ReadAllBytes(Child(root,name)));
                    Text(Work(root,id+"/existing.json"),Catalog.Json.Serialize(existing));
                    if(prev!=null)Write(Work(root,id+"/previous.json"),File.ReadAllBytes(Child(root,Meta)));
                    string pending=Work(root,"rollback.json");
                    Text(pending,Catalog.Json.Serialize(id));
                    try {
                        foreach(var name in files) {
                            string target=Child(root,name);
                            if(name!=Meta && next.files.ContainsKey(name) && File.Exists(target) &&
                               Catalog.Hash(target)==next.files[name]) continue;
                            if(name==Meta || next.files.ContainsKey(name))
                                Write(target,File.ReadAllBytes(Child(stage,name)));
                            else if(File.Exists(target)) File.Delete(target);
                        }
                        if(app=="server") Directory.CreateDirectory(Child(root,"packages"));
                        Read(root,app,true);
                        Test(root,app);
                        File.Delete(pending);
                    } catch {
                        Restore(root,app);
                        throw;
                    }
                }
            } finally {
                if(!File.Exists(Work(root,"rollback.json"))) {
                    // Only remove the files extracted into this operation's fresh directory.
                    try {Directory.Delete(stage,true);} catch(IOException) {} catch(UnauthorizedAccessException) {}
                }
            }
        }
    }
}
