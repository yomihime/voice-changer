#pragma once
#include "panel.hpp"
#include <wincrypt.h>

namespace vc {
inline bool copyText(HWND owner, const Text& text) {
    if (text.empty()) return false;
    const size_t bytes = (text.size()+1)*sizeof(wchar_t);
    auto memory = GlobalAlloc(GMEM_MOVEABLE,bytes);
    if (!memory) return false;
    if (auto data = GlobalLock(memory)) {
        memcpy(data,text.c_str(),bytes);
        GlobalUnlock(memory);
        if (OpenClipboard(owner)) {
            const bool copied = EmptyClipboard() && SetClipboardData(CF_UNICODETEXT,memory);
            if (copied) {
                // Exclude the code from Windows clipboard history and cloud sync.
                auto marker = GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT,sizeof(DWORD));
                if (marker && !SetClipboardData(RegisterClipboardFormatW(L"ExcludeClipboardContentFromMonitorProcessing"),marker))
                    GlobalFree(marker);
            }
            CloseClipboard();
            if (copied) return true;
        }
    }
    GlobalFree(memory);
    return false;
}

// Copy the exact public DER bytes whose fingerprint was reported by this Host.
inline bool exportCertificate(const Json& live, const fs::path& destination) {
    fs::path source(field(live,"certificate_path"));
    if (!source.is_absolute() || source.filename()!=L"server.cer" ||
        _wcsicmp(destination.extension().c_str(),L".cer")) return false;
    std::ifstream input(source,std::ios::binary | std::ios::ate);
    if (!input || input.tellg()<=0 || input.tellg()>65536) return false;
    std::vector<BYTE> data(size_t(input.tellg()));
    input.seekg(0);
    if (!input.read(reinterpret_cast<char*>(data.data()),data.size())) return false;
    auto cert=CertCreateCertificateContext(X509_ASN_ENCODING,data.data(),DWORD(data.size()));
    if (!cert) return false;
    BYTE digest[32]{};
    DWORD length=sizeof digest;
    const bool ok=CertGetCertificateContextProperty(cert,CERT_SHA256_HASH_PROP_ID,digest,&length)!=FALSE;
    CertFreeCertificateContext(cert);
    Text actual;
    for (auto value:digest) {
        wchar_t pair[3];
        swprintf_s(pair,L"%02x",value);
        actual+=pair;
    }
    auto expected=field(live,"certificate_sha256");
    expected.erase(std::remove(expected.begin(),expected.end(),L':'),expected.end());
    if (!ok || _wcsicmp(expected.c_str(),actual.c_str())) return false;
    std::ofstream output(destination,std::ios::binary);
    output.write(reinterpret_cast<const char*>(data.data()),data.size());
    output.close();
    return !!output;
}

inline void App::lanAction(int id) {
    if (id==RevertLan) { resetLan(); securityPage=false; return; }
    if (id==LanSecurity) {
        securityPage=!securityPage;
        return;
    }
    auto selectAddress=[&](int anchor) {
        auto options=addresses();
        Args labels;
        Text selected;
        for (auto& ip:options) {
            auto adapter=field(get(lan,"interfaces"),utf8(ip).c_str());
            auto label=ip+(adapter.empty()?Text{}:L"   ·   "+adapter);
            labels.push_back(label);
            if (ip==lanIp) selected=label;
        }
        int n=options.size()==1 ? 0 : menu(anchor,labels,selected);
        if (n<0 || locked()) return false;
        if (lanIp!=options[n]) remoteDevice=false;
        lanIp=options[n];
        return true;
    };
    if (id>=LanMode && id<=SaveLan) {
        if (locked() || !lan.is_object()) return;
        if (id==LanMode) {
            if (lanIp.empty()) selectAddress(id);
            else {
                lanIp.clear(); remoteDevice=wan=false;
                useHttps=requirePair=true; tlsCert.clear(); tlsKey.clear(); change(wanBox,L"");
            }
        } else if (id==LanIp) selectAddress(id);
        else if (id==WanMode) {
            wan=!wan;
            if (wan) {
                if (lanIp.empty() && !selectAddress(id)) {wan=false;return;}
                useHttps=requirePair=true;
                remoteDevice=false;
            } else {
                auto local=addresses();
                if (std::find(local.begin(),local.end(),lanIp)==local.end()) lanIp.clear();
                change(wanBox,L"");
            }
            tlsCert.clear(); tlsKey.clear();
        } else if (id==LanHttps && !wan) {
            if (useHttps && !ask(tr(L"关闭 HTTPS 也会关闭配对和远程设备控制。内网设备可以查看模型和更改推理设置，部分设置会保留。语音将明文传输。仅限可信网络，确定继续？",
                L"暗号化、ペアリング、遠隔操作をオフにします。LAN 内からモデルの参照と設定変更が可能です。一部の設定は保存され、音声は平文になります。続けますか？",
                L"Disable HTTPS, pairing and remote device control? LAN users can view models and change settings. Some settings persist. Audio travels unencrypted. Use only on a trusted network."))) return;
            useHttps=!useHttps;
            if (!useHttps) {requirePair=remoteDevice=false; tlsCert.clear();tlsKey.clear();}
        } else if (id==LanPairing && !wan && useHttps) {
            if (requirePair && !ask(tr(L"允许内网设备免配对查看模型、切换音色并更改推理设置？部分设置会保留。远程音频设备控制将关闭。",
                L"LAN 内から認証なしでモデルの参照、切替、設定変更を許可しますか？一部の設定は保存されます。音声の遠隔操作は無効になります。",
                L"Anyone on this LAN can view models, switch voices and change inference settings. Some settings persist. Remote audio control will be disabled. Continue?"))) return;
            requirePair=!requirePair;
            if (!requirePair) remoteDevice=false;
        } else if (id==TlsAuto) { tlsCert.clear();tlsKey.clear(); }
        else if (id==TlsCert || id==TlsKey) {
            Text path=pick(win,id==TlsCert?L"PEM (*.pem;*.crt)\0*.pem;*.crt\0\0":L"PEM (*.pem;*.key)\0*.pem;*.key\0\0");
            if (!path.empty() && !locked()) (id==TlsCert?tlsCert:tlsKey)=path;
        } else if (id==DeviceAccess) {
            if (!lanIp.empty() && !wan && requirePair && supportsDevice()) remoteDevice=!remoteDevice;
        } else if (id==SaveLan) {
            auto options=addresses();
            Text domain=wan?content(wanBox):Text{};
            if (wan && (domain.find(L'.')==Text::npos || domain.find_first_not_of(L"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-")!=Text::npos)) {
                securityPage=true;
                note(tr(L"请填写外网域名或公网 IPv4，不含协议、端口或路径。",L"ドメイン名かグローバル IPv4 のみ入力してください。",
                        L"Enter a public domain or IPv4, without scheme, port or path."),true);
                return;
            }
            if (tlsCert.empty()!=tlsKey.empty() || (!tlsCert.empty() && tlsCert==tlsKey)) {
                securityPage=true;
                note(tr(L"请选择证书链和独立私钥，或改用自动证书。",L"証明書と別の秘密鍵を選ぶか、自動に戻してください。",
                        L"Choose a certificate and separate key, or use automatic TLS."),true);
                return;
            }
            int requested=portOf(content(portBox));
            if (!requested) {
                note(tr(L"请输入 1–65535 之间的端口。",L"ポートは 1～65535 を指定してください。",L"Enter a port from 1 to 65535."),true);
                SetFocus(portBox);
                return;
            }
            if (!lanIp.empty() && std::find(options.begin(),options.end(),lanIp)==options.end()) {
                note(tr(L"请选择可用的私网地址。",L"利用可能な IP アドレスを選択してください。",L"Choose an available private address."),true);
                return;
            }
            if (wan && (domain!=field(lan,"wan_host") || lanIp!=field(lan,"ip") || requested!=port) &&
                !ask(tr(L"允许配对的外网客户端查看模型、切换音色和更改推理设置？部分设置会保留。仅向可信设备提供配对码。",
                        L"外部のペアリング済み端末にモデルの参照や設定変更を許可しますか？一部の設定は保存されます。コードは信頼できる相手だけに渡してください。",
                        L"Allow paired WAN clients to view models, switch voices and change inference settings? Some settings persist. Only share the code with trusted clients."))) return;
            bool grant=!lanIp.empty() && supportsDevice() && remoteDevice && requirePair && !wan;
            if (grant && (get(lan,"server_device")!=true || field(lan,"ip")!=lanIp) &&
                !ask(tr(L"允许配对客户端远程控制服务器上的麦克风和扬声器？\n客户端断开后，服务器音频可能继续运行。",
                        L"ペアリングした端末にサーバーのマイクとスピーカーの操作を許可しますか？\n切断後も音声処理が続くことがあります。",
                        L"Allow paired clients to control this server’s microphone and speakers?\nServer audio can continue after disconnection."))) return;
            if (!locked()) command(id,{L"lan",L"set",L"--port",std::to_wstring(requested),
                L"--ip",lanIp.empty()?L"off":lanIp,L"--server-device",grant?L"on":L"off",
                L"--https",useHttps?L"on":L"off",L"--pairing",requirePair?L"on":L"off",
                L"--wan-host",domain.empty()?L"off":domain,L"--tls-cert",tlsCert.empty()?L"off":tlsCert,
                L"--tls-key",tlsKey.empty()?L"off":tlsKey},false,
                [this](Json j) { overrideActive=false; securityPage=false; loadLan(get(j,"lan")); });
        }
        return;
    }
    if (!canPair()) return;
    const auto live=get(state,"lan");
    const auto owner=host.instance;
    auto copy=[this,id](const Text& text) {
        if (copyText(win,text)) note(name(id)+L"   ✓");
        else note(tr(L"无法复制，请重试。",L"コピーできません。もう一度お試しください。",L"Could not copy. Try again."),true);
    };
    if (id==CopyAddress) { copy(addressOf(live)); return; }
    if (id==Certificate) {
        if (!ask(tr(L"请仅将此公钥证书传给可信客户端，并核对指纹。",
                    L"公開証明書のみを信頼できる端末に渡し、指紋を照合してください。",
                    L"Share only this public certificate with trusted clients. Verify the fingerprint.")+
                    L"\n\nSHA-256\n"+field(live,"certificate_sha256"))) return;
        auto destination=pick(win,L"X.509 (*.cer)\0*.cer\0\0",true,true);
        if (destination.empty()) return;
        if (canPair() && owner==host.instance && exportCertificate(live,destination)) note(name(id)+L"   ✓");
        else note(tr(L"证书校验或保存失败。",L"証明書の検証または保存に失敗しました。",L"Certificate verification or export failed."),true);
        return;
    }
    if (id!=CopyPair && !ask(name(id)+L" ?\n\n"+
        (get(live,"pairing")==false?tr(L"断开当前远程会话并暂停新连接。",L"接続を切断し、新しい接続を停止します。",L"Disconnect remote sessions and pause new connections."):
        tr(L"旧配对码将立即失效，已配对的客户端会断开。",L"現在のコードは無効になり、ペアリング済みの端末は切断されます。",
           L"The previous code will expire and paired clients will be disconnected.")))) return;
    if (!canPair() || owner!=host.instance) return;
    Args args{L"lan",id==CopyPair?L"pair":id==RotatePair?L"rotate":L"disconnect",
              L"--port",std::to_wstring(port),L"--instance",owner};
    run(name(id),[c=cli,args] {
        // Neither raw command output nor a failed parser's exception may enter the activity log.
        try { return c.call(args); } catch (...) { return Json(); }
    },[this,id,copy,owner](Json result) {
        if (get(result,"ok")!=true || !canPair() || owner!=host.instance)
            note(tr(L"配对操作失败，请检查服务状态。",L"サーバーの状態を確認してください。",L"Pairing action failed. Check server status."),true);
        else if (id==CopyPair) copy(field(result,"pairing_code"));
        else note(name(id)+L"   ✓");
    });
}
} // namespace vc
