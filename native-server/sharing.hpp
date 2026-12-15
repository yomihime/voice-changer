#pragma once
#include "panel.hpp"

namespace vc {
inline const Json& poolOf(const Json& state) {
    return get(get(state,"audio_session"),"shared_pool");
}
inline bool sessionIdValid(const Text& id) {
    return id.size()==32 && id.find_first_not_of(L"0123456789abcdef")==Text::npos;
}
inline bool configurable(const Json& pool) {
    auto& limit=get(pool,"limit");
    return limit.is_number_integer() && limit>=1 && limit<=5 && get(pool,"lan_enabled").is_boolean();
}

// Freeze both the instance and the displayed session across the modal dialog.
// A lane number is a display position only. Never use it to address a session.
struct SharedCommand {
    Text owner, session;
    int limit;
    bool lan;

    Text route(const Json& fresh, int action, int requested=0) const {
        auto& pool=poolOf(fresh);
        if (!valid(fresh) || owner.empty() || field(fresh,"instance_id")!=owner || !configurable(pool)) return {};
        if (action==SharedStop) {
            if (sessionIdValid(session))
                for (auto& row:get(pool,"lanes"))
                    if (field(row,"id")==session) return L"shared/stop/"+session;
            return {};
        }
        // Write only the selected field. A concurrent LAN revocation must
        // survive a limit change, even if it happens after the status probe.
        if (action==SharedLan) {
            if (get(pool,"lan_enabled")!=lan || (!lan && !get(fresh,"lan").is_object())) return {};
            return lan?L"shared/lan/0":L"shared/lan/1";
        }
        if (action!=SharedLimit || get(pool,"limit")!=limit || requested<1 || requested>5 ||
            get(get(fresh,"audio_session"),"shared_active")>requested) return {};
        return L"shared/limit/"+std::to_wstring(requested);
    }
};

inline void App::sharingAction(int id) {
    if (page!=Sharing || busy()) return;
    auto& pool=poolOf(state);
    if (!online() || !host.owns(state) || !configurable(pool)) return;
    SharedCommand command{host.instance,buttons.at(id).sessionId,get(pool,"limit").get<int>(),
                          get(pool,"lan_enabled")==true};
    int limit=command.limit;
    if (id==SharedLimit) {
        int n=menu(id,{L"1",L"2",L"3",L"4",L"5"},std::to_wstring(limit));
        if (n<0 || n+1==limit) return;
        limit=n+1;
        if (get(get(state,"audio_session"),"shared_active")>limit) {
            note(tr(L"上限不能低于当前会话数。",L"利用中のセッション数より小さくできません。",
                    L"The limit cannot be lower than the active session count."),true);
            return;
        }
    } else if (id==SharedLan) {
        if (!ask(command.lan ?
            tr(L"关闭局域网共享并停止所有远程共享会话？",L"LAN 共有を無効にして、すべてのリモート共有セッションを停止しますか？",
               L"Disable LAN sharing and stop all remote shared sessions?") :
            tr(L"允许已配对的局域网客户端共享此引擎？仅在可信网络中开启。",
               L"ペアリング済みの端末とエンジンを共有しますか？ 信頼できる LAN でのみ有効にしてください。",
               L"Allow paired LAN clients to share this engine? Only enable on trusted networks."))) return;
    } else {
        if (!sessionIdValid(command.session) ||
            !ask(name(SharedStop)+L"   #"+command.session.substr(0,8)+L" ?")) return;
        id=SharedStop;
    }

    auto rejected=tr(L"会话或设置可能已变更，请核对最新状态。",
                     L"セッションまたは設定が変わった可能性があります。最新の状態を確認してください。",
                     L"The session or settings may have changed. Check the latest status.");
    if (busy() || closing || !host.owns(state) || command.route(state,id,limit).empty()) {
        note(rejected,true);
        return;
    }
    run(name(id),[p=port,command,id,limit] {
        Connection conn(p);
        auto route=command.route(conn.request(L"status"),id,limit);
        return route.empty()?Json():conn.request(route,command.owner);
    },[this,id,rejected](Json result) {
        if (valid(result) && host.owns(result)) note(name(id)+L"   ✓");
        else note(rejected,true);
    });
}

inline Text metric(const Json& row,const char* key,int precision=0,const Text& suffix={}) {
    if (!get(row,key).is_number()) return L"—";
    wchar_t value[48];
    if (_snwprintf_s(value,_TRUNCATE,L"%.*f",precision,get(row,key).get<double>())<0) return L"—";
    return value+suffix;
}

inline void App::drawSharing(Surface s,int x,int w,int bottom) {
    auto p=s.p;
    auto& audioState=get(state,"audio_session");
    auto& pool=poolOf(state);
    if (!online() || !pool.is_object()) {
        s.box(x,84,w,140,p.paper,16,p.line);
        s.label(x+22,99,w-222,36,L"Hybrid",p.ink,19,600);
        button(GoPolicy,x+w-174,98,151,Soft,true,name(Policy));
        s.label(x+22,147,w-44,62,online()?
            tr(L"暂无共享状态。请在客户端加载支持共享的模型并检查引擎状态。",
               L"共有状態を取得できません。クライアントで対応モデルを読み込み、エンジンの状態を確認してください。",
               L"Shared sessions are unavailable. Load a compatible model in the client and check the engine status.") :
            tr(L"启动服务后，各客户端可单独选择推理路线。多人使用时，可在推理策略中提前预热常用路线。",
               L"起動後は各クライアントで実行方法を選べます。複数人で使う場合は「推論ポリシー」で事前に読み込めます。",
               L"Start the server to let each client choose its own route. For multiple users, prepare common routes in Inference before starting."),
            p.muted,15,400,DT_WORDBREAK);
        return;
    }
    bool edit=host.owns(state) && !busy() && configurable(pool);
    bool allowed=get(pool,"lan_enabled")==true;
    s.box(x,84,w,152,p.paper,16,p.line);
    s.label(x+22,96,w-395,36,L"Hybrid   ·   "+field(pool,"mode",L"—"),p.ink,19,600);
    button(SharedLimit,x+w-371,96,132,Selector,edit,name(SharedLimit)+L"    "+field(pool,"limit",L"—"),36);
    bool listening=get(state,"lan").is_object();
    button(SharedLan,x+w-230,96,208,allowed?ToggleOn:ToggleOff,edit && (allowed || listening),
           !listening && !allowed?tr(L"未监听局域网",L"LAN 待ち受け停止",L"LAN not listening"):
           name(SharedLan)+L"   "+(allowed?tr(L"开",L"オン",L"On"):tr(L"关",L"オフ",L"Off")),36);
    s.label(x+22,135,w-44,24,
            tr(L"上限不保证实时性能。上限与局域网权限在服务重启后重置。",
               L"上限はリアルタイム性能の保証ではありません。上限と LAN 許可はサーバー再起動でリセットされます。",
               L"The limit does not guarantee real-time performance. Limit and LAN access reset on restart."),p.muted,14);
    int unit=(w-44)/4;
    auto resource=[&](int n,const Text& key,const Text& value) {
        s.label(x+22+unit*n,166,unit-6,23,key,p.muted,14);
        s.label(x+22+unit*n,188,unit-6,34,value,p.ink,18,600);
    };
    resource(0,L"CPU",metric(pool,"cpu_percent",1,L"%"));
    resource(1,L"GPU",metric(pool,"gpu_percent",1,L"%"));
    resource(2,tr(L"可用内存",L"空きメモリ",L"Free RAM"),metric(pool,"memory_free_mib",0,L" MiB"));
    resource(3,tr(L"可用显存",L"空き VRAM",L"Free VRAM"),metric(pool,"vram_free_mib",0,L" MiB"));

    s.box(x,250,w,bottom-250,p.paper,16,p.line);
    auto reason=field(audioState,"shared_reason");
    Text status=reason==L"shared_memory"?tr(L"内存不足",L"メモリ不足",L"Low memory"):
        reason==L"shared_vram"?tr(L"显存不足",L"VRAM 不足",L"Low VRAM"):
        reason==L"shared_capacity"?tr(L"已满",L"上限に到達",L"At capacity"):
        reason==L"shared_overload"?tr(L"负载过高，暂停接入",L"高負荷のため受付停止",L"Paused due to high load"):
        audio() && get(audioState,"shared_active")==0?tr(L"独占使用中",L"排他利用中",L"Exclusive session"):
        get(pool,"lanes").size()<get(audioState,"shared_active")?tr(L"等待会话数据",L"情報の取得待ち",L"Waiting for session data"):
        get(audioState,"shared_switch")==false?tr(L"仅当前模型",L"現在のモデルのみ",L"Current model only"):
        tr(L"支持独立切换模型",L"個別にモデル変更可",L"Per-session model switching");
    s.label(x+22,257,w/2-22,30,tr(L"使用中",L"利用中",L"Active")+L"    "+field(audioState,"shared_active")+
            L" / "+field(audioState,"shared_capacity"),p.ink,18,600);
    s.label(x+w/2,257,w/2-22,30,status,reason.empty()?p.muted:p.red,14,600,DT_RIGHT);
    if (get(pool,"lanes").empty()) {
        s.box(x+22,298,w-44,1,p.line);
        s.label(x+22,299,w-44,bottom-299,get(audioState,"shared_active")==0?
                tr(L"暂无共享会话",L"共有セッションはありません",L"No shared sessions"):
                tr(L"正在获取会话数据…",L"セッション情報を取得中…",L"Retrieving session data…"),
                p.muted,16,500,DT_CENTER);
        return;
    }
    auto columns=[&](int y,int h,bool header,const Args& cells) {
        int span=w-132;
        const int widths[]{30,10,12,16,17,15};
        int pos=0;
        for (int i=0;i<6;++i) {
            int start=span*pos/100;
            pos+=widths[i];
            s.label(x+22+start,y,span*pos/100-start-4,h,cells[i],header?p.muted:p.ink,
                    header?13:14,header?400:500,i?DT_RIGHT:DT_LEFT);
        }
    };
    columns(287,24,true,{tr(L"会话",L"セッション",L"Session"),L"Slot",L"RTF",
        tr(L"队列",L"待機",L"Queue")+L" ms",tr(L"块数",L"ブロック",L"Blocks"),tr(L"失败",L"失敗",L"Errors")});
    const int rowHeight=std::min(62,(bottom-319)/5);
    for (int i=0;i<5;++i) {
        int y=312+i*rowHeight;
        s.box(x+22,y,w-44,1,p.line);
        const auto& lanes=get(pool,"lanes");
        auto row=std::find_if(lanes.begin(),lanes.end(),[i](const Json& item){return get(item,"lane")==i;});
        if (row==lanes.end()) {
            s.label(x+22,y,w-44,rowHeight,L"—",p.muted,14);
            continue;
        }
        auto session=field(*row,"id");
        auto source=get(*row,"remote")==true?L"LAN":tr(L"本机",L"ローカル",L"Local");
        columns(y,rowHeight,false,{source+L"  #"+session.substr(0,8),field(*row,"slot",L"—"),
            metric(*row,"rtf",2),metric(*row,"queue_ms",1),metric(*row,"blocks"),metric(*row,"failures")});
        int id=SharedStop+i;
        button(id,x+w-98,y+(rowHeight-34)/2,76,Danger,edit && sessionIdValid(session),name(WorkerStop),34);
        buttons.at(id).sessionId=session;
    }
}
} // namespace vc
