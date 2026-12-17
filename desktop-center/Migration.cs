using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Runtime.InteropServices;
using Map=System.Collections.Generic.Dictionary<string,object>;

namespace VoiceChanger {
    // Read user-selected local files only. Never run the old installation or load its models.
    static class Migration {
        [StructLayout(LayoutKind.Explicit,Size=52)]
        struct FileInfoNative {
            [FieldOffset(0)] public FileAttributes attributes;
            [FieldOffset(40)] public uint links;
        }
        [DllImport("kernel32.dll")]
        static extern bool GetFileInformationByHandle(Microsoft.Win32.SafeHandles.SafeFileHandle handle,out FileInfoNative info);
        static FileStream Open(string file) {
            var stream=File.OpenRead(file);
            FileInfoNative info;
            if(GetFileInformationByHandle(stream.SafeFileHandle,out info) && info.links==1 &&
               (info.attributes & (FileAttributes.ReparsePoint|FileAttributes.Device|FileAttributes.Directory))==0)return stream;
            stream.Dispose();
            throw new InvalidDataException("Linked file");
        }
        static Map Read(string file) {
            using(var stream=Open(file)) {
                if(stream.Length>1048576)throw new InvalidDataException();
                using(var reader=new StreamReader(stream,new UTF8Encoding(false,true))) {
                    var data=Catalog.Json.Deserialize<Map>(reader.ReadToEnd());
                    if(data==null)throw new InvalidDataException();
                    return data;
                }
            }
        }
        static Map Select(Map source,string keys) {
            var result=new Map();
            foreach(var key in keys.Split(' ')) {
                object value;
                if(source.TryGetValue(key,out value) && !(value is Map))result.Add(key,value);
            }
            return result;
        }
        static void Require(bool valid) {
            if(!valid)throw new InvalidDataException();
        }
        static int Number(object value,int min,int max) {
            Require(value is int && (int)value>=min && (int)value<=max);
            return (int)value;
        }
        static void Ratio(object value,double max=1) {
            Require(value is int || value is decimal || value is double);
            double n=Convert.ToDouble(value);
            Require(n>=0 && n<=max);
        }
        // Mirror the native client's readers. An invalid section would prevent future saves.
        static bool Profile(string value) {
            if(value==null || value.Length>21)return false;
            if(value=="" || new[]{"cuda-all","cuda-all-e","cuda-all-d","cuda-all-f","cuda-all-g","cpu","cuda-vec","cuda",
                "cuda-f0","cuda-vec-only","cuda-vec-f0","cuda-f0-rvc","cpu-compact","ort"}.Contains(value))return true;
            var stages=Regex.Replace(value,@"-q[aedfg]\z","").Split('-');
            if(stages.Length!=4 || stages[0]!="mix")return false;
            string[] precision={"ae","afg","ad"};
            for(int i=0;i<3;i++)
                if(!Regex.IsMatch(stages[i+1],@"\A(?:[rnco]|v(?:[0-9]|1[0-5])[ah]|g(?:[0-9]|1[0-5])["+precision[i]+@"])\z"))return false;
            return true;
        }
        static Map Desktop(Map data) {
            Number(data["port"],1,65535);
            Number(data["page"],0,3);
            if(data.ContainsKey("language"))Number(data["language"],0,3);
            var bounds=(System.Collections.IList)data["window"];
            Require(bounds.Count==4);
            for(int i=0;i<4;i++)Number(bounds[i],i<2?-100000:0,i<2?100000:32768);
            foreach(var key in new[]{"hybridProfile","beatriceProfile"})
                if(data.ContainsKey(key))Require(Profile(data[key] as string));
            if(data.ContainsKey("hybridRuntime"))Require(new[]{"auto","torch","ort","ov"}.Contains(data["hybridRuntime"] as string));
            return Select(data,"format host port page language theme accent closeAction hybridProfile beatriceProfile hybridRuntime window");
        }
        static Map Audio(Map data) {
            Require(data["input"] is string && data["output"] is string && data["monitor"] is string && data["dry"] is bool);
            var gains=(System.Collections.IList)data["gains"];
            Require(gains.Count==3);
            foreach(var gain in gains)Ratio(gain,10);
            if(data.ContainsKey("autoClear"))Require(data["autoClear"] is bool);
            if(data.ContainsKey("bufferLimitMs"))Number(data["bufferLimitMs"],300,3000);
            var audio=Select(data,"format input output monitor dry gains autoClear bufferLimitMs");
            if(data.ContainsKey("processing")) {
                var dsp=(Map)data["processing"];
                Require(dsp["denoise"] is bool);
                Ratio(dsp["gate"],.5);
                int high=Number(dsp["highPassHz"],0,2000),low=Number(dsp["lowPassHz"],0,20000);
                Require((high==0 || high>=20) && (low==0 || (low>=1000 && low>high)));
                audio["processing"]=Select(dsp,"denoise gate highPassHz lowPassHz");
            }
            return audio;
        }
        static Map Bindings(Map data) {
            var bindings=new Map();
            foreach(var name in "toggleLive previous next pitchDown pitchUp bypass record reset".Split(' ')) {
                if(!data.ContainsKey(name))continue;
                int chord=Number(data[name],1,int.MaxValue);
                int mod=chord&65535,key=chord>>16;
                Require(mod>=1 && mod<=7 && !bindings.ContainsValue(chord));
                Require(mod!=2 || (key!='O' && (key<'1' || key>'4')));
                Require((key>='0' && key<='9') || (key>='A' && key<='Z') ||
                    (key>=96 && key<=105) || (key>=112 && key<=135 && key!=123));
                bindings[name]=chord;
            }
            return bindings;
        }
        static Map Preferences(string name,Map data) {
            if(name=="settings.json") {
                var ui=Select(data,"language theme accent");
                foreach(var key in ui.Keys.ToArray())if(!(ui[key] is int))ui.Remove(key);
                object action;
                if(data.TryGetValue("nativeCloseAction",out action) && new[]{"ask","tray","exit"}.Contains(action as string))
                    ui.Add("nativeCloseAction",action);
                return ui;
            }
            object format;
            if(!data.TryGetValue("format",out format))throw new InvalidDataException();
            if(name=="client.json" && "vc-client-1".Equals(format) && "127.0.0.1".Equals(data["host"]))
                return Desktop(data);
            if(name=="audio.json" && "vc-routes-1".Equals(format))return Audio(data);
            if(name=="hotkeys.json" && "vc-hotkeys-1".Equals(format))
                return new Map{{"format",format},{"bindings",Bindings((Map)data["bindings"])}};
            if(name=="models.json" && "vc-models-1".Equals(format)) {
                var presets=new Map();
                foreach(var pair in (Map)data["presets"]) {
                    Require(pair.Key.StartsWith("[") && pair.Key.EndsWith("]"));
                    var preset=(Map)pair.Value;
                    Number(preset["tran"],-24,24);
                    Ratio(preset["protect"],.5);
                    Ratio(preset["indexRatio"]);
                    if(preset.ContainsKey("speaker"))Number(preset["speaker"],0,255);
                    if(preset.ContainsKey("volumeMode"))Require(new[]{"rms","sqrt","off"}.Contains(preset["volumeMode"] as string));
                    foreach(var key in new[]{"rmvpeThreshold","rmsMixRate"})
                        if(preset.ContainsKey(key))Ratio(preset[key]);
                    presets[pair.Key]=Select(preset,"tran indexRatio protect beatriceChunk chunk extraFrames crossfadeFrames rmsMixRate volumeMode rmvpeThreshold speaker");
                }
                return new Map{{"format",format},{"presets",presets}};
            }
            throw new InvalidDataException();
        }
        static void WriteNew(string path,Map data) {
            var folder=Path.GetDirectoryName(path);
            Directory.CreateDirectory(folder);
            string temp=Install.Child(folder,Guid.NewGuid().ToString("N")+".tmp");
            byte[] content=Encoding.UTF8.GetBytes(Catalog.Json.Serialize(data));
            Require(content.Length<=(Path.GetFileName(path)=="hotkeys.json"?16384:1048576));
            var stream=File.Open(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None);
            try {
                using(stream)stream.Write(content,0,content.Length);
                File.Move(temp,path);
            } catch {
                File.Delete(temp);
                throw;
            }
        }
        static void Slot(string folder,string target,CancellationToken token) {
            var data=Read(Install.Child(folder,"params.json"));
            object kind;
            if(!data.TryGetValue("voiceChangerType",out kind) || !("RVC".Equals(kind) || "BeatriceV2".Equals(kind)))
                throw new InvalidDataException();
            // The worker writes -1 for a slot whose number is assigned by its directory.
            if(data.ContainsKey("slotIndex")) {
                int number=Number(data["slotIndex"],-1,499);
                Require(number==-1 || number.ToString()==Path.GetFileName(target));
            }
            string model=(string)data["modelFile"];
            bool onnx=Path.GetExtension(model).ToLowerInvariant()==".onnx",bea="BeatriceV2".Equals(kind);
            if(bea) {
                Require("2.0.0-rc.0".Equals(data["version"]) &&
                    (!data.ContainsKey("indexFile") || "".Equals(data["indexFile"])));
                var voices=(Map)data["speakers"];
                Require(voices.Count>=1 && voices.Count<=(onnx?1:256));
                for(int i=0;i<voices.Count;i++) {
                    string voice=voices[i.ToString()] as string;
                    Require(!String.IsNullOrEmpty(voice) && voice.Length<=128 && !voice.Any(Char.IsControl));
                }
                if(onnx)Require(new[]{80,160,200}.Contains((int)data["beatriceBlockMs"]));
            } else if(data.ContainsKey("isONNX"))Require(onnx.Equals(data["isONNX"]));
            if(data.ContainsKey("hybridFile") && !"".Equals(data["hybridFile"]))
                Require(!bea && Path.ChangeExtension(model,".hybrid.onnx").Equals(data["hybridFile"]));
            var stage=Install.Child(Path.GetDirectoryName(target),".import-"+Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(stage);
            try {
                var types=new System.Collections.Generic.Dictionary<string,string>{
                    {"modelFile",bea?".zip .onnx":".pth .onnx"},{"hybridFile",".onnx"},
                    {"indexFile",".index"},{"iconFile",".png .jpeg .jpg .bmp"}};
                foreach(var pair in types) {
                    object value;
                    if(!data.TryGetValue(pair.Key,out value) || value==null || "".Equals(value)) {
                        if(pair.Key=="modelFile")throw new InvalidDataException();
                        continue;
                    }
                    var leaf=value as string;
                    if(leaf==null || leaf.StartsWith(".") || leaf.Contains("/") || leaf.Contains("\\") ||
                       !pair.Value.Split(' ').Contains(Path.GetExtension(leaf).ToLowerInvariant()))
                        throw new InvalidDataException();
                    using(var input=Open(Install.Child(folder,leaf)))
                    using(var output=File.Open(Install.Child(stage,leaf),FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
                        if(input.Length==0)throw new InvalidDataException();
                        if(bea && pair.Key=="modelFile" && onnx)Require(input.Length<=64*1024*1024);
                        var buffer=new byte[1048576];
                        int size;
                        while((size=input.Read(buffer,0,buffer.Length))>0) {
                            token.ThrowIfCancellationRequested();
                            output.Write(buffer,0,size);
                        }
                    }
                }
                var meta=Select(data,"slotIndex voiceChangerType name description credit termsOfUseUrl modelFile hybridFile indexFile iconFile defaultTune defaultIndexRatio defaultProtect isONNX modelType samplingRate f0 embChannels embOutputLayer useFinalProj deprecated embedder override_embedder sampleId version precision dstId");
                object speakers;
                if(data.TryGetValue("speakers",out speakers) && speakers is Map)meta.Add("speakers",speakers);
                if(bea && onnx)meta.Add("beatriceBlockMs",data["beatriceBlockMs"]);
                WriteNew(Install.Child(stage,"params.json"),meta);
                token.ThrowIfCancellationRequested();
                Directory.Move(stage,target);
            } finally {
                if(Directory.Exists(stage)) {
                    foreach(var file in Directory.GetFiles(stage))File.Delete(file);
                    Directory.Delete(stage);
                }
            }
        }
        static FileStream Lock(string root,string name,bool source) {
            var path=Install.Child(root,name);
            if(source && !File.Exists(path))return null;
            if(!source)Directory.CreateDirectory(Path.GetDirectoryName(path));
            try {return File.Open(path,source?FileMode.Open:FileMode.OpenOrCreate,FileAccess.Read,FileShare.None);}
            catch(IOException){throw new IOException("Close both installations and stop the Host before importing.");}
        }
        public static int[] Import(string from,string root,string app,CancellationToken token) {
            from=Program.Local(from).TrimEnd('\\');
            root=Program.Local(root).TrimEnd('\\');
            if((root+"\\").StartsWith(from+"\\",StringComparison.OrdinalIgnoreCase) ||
               (from+"\\").StartsWith(root+"\\",StringComparison.OrdinalIgnoreCase) ||
               !File.Exists(Install.Child(from,Install.Exe(app))))throw new IOException("Choose a separate "+Install.Display(app)+" folder.");
            bool server=app=="server";
            var result=new int[2];
            using(Lock(from,".desktop/app.lock",true))
            using(Lock(root,".desktop/app.lock",false))
            using(server?Lock(from,"state/component.lock",true):null)
            using(server?Lock(root,"state/component.lock",false):null) {
                Install.Read(root,app,true);
                Action<Action> attempt=work=>{
                    token.ThrowIfCancellationRequested();
                    try {work();result[0]++;}
                    catch(OperationCanceledException){throw;}
                    catch(Exception){result[1]++;}
                };
                foreach(var name in server?new[]{"settings.json"}:new[]{"client.json","audio.json","models.json","hotkeys.json"}) {
                    var relative=(server?".runtime/server-gui/":"config/")+name;
                    var file=Install.Child(from,relative);
                    if(!File.Exists(file))continue;
                    attempt(()=>{
                        var target=Install.Child(root,relative);
                        if(File.Exists(target))throw new IOException();
                        var data=Preferences(name,Read(file));
                        if(data.Count==0)throw new InvalidDataException();
                        WriteNew(target,data);
                    });
                }
                if(server) {
                    const string slots="server/model_dir";
                    var old=Install.Child(from,slots);
                    if(Directory.Exists(old))foreach(var dir in Directory.EnumerateDirectories(old)) {
                        var number=Path.GetFileName(dir);
                        int slot;
                        if(!int.TryParse(number,out slot) || slot<0 || slot>=500 || number!=slot.ToString())continue;
                        attempt(()=>{
                            var target=Install.Child(root,slots+"/"+number);
                            if(Directory.Exists(target))throw new IOException();
                            Slot(Install.Child(old,number),target,token);
                        });
                    }
                }
            }
            return result;
        }
    }
}
