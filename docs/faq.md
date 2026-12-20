# 困ったときとデータの移行

[使い方](README.md) · 日本語 · [简体中文](faq.zh-CN.md) · [English](faq.en.md)

## 音が出ない、声が変わらない

- **マイクのメーターが動かない**　入力機器と Windows のマイクへのアクセス許可を確認し、機器を選び直します。
- **自分にだけ聞こえない**　モニターにヘッドホンを指定し、小さな音量から試します。主出力とモニターは別々に設定できます。
- **通話相手に届かない**　仮想オーディオケーブルを使う場合、Client の主出力をケーブルの再生側に、通話アプリのマイクを録音側にします。参加前に通話アプリの入力メーターを確認してください。
- **元の声が聞こえる**　原音の直通をオフにし、通話アプリが物理マイクを直接使っていないか確認します。

## 音切れと遅延

**最初から声が遅れて聞こえるとき**　いつものゲームも開いて、Hybrid の RVC を単独で試してみてください。モデル設定で 200 ms から 160 ms、120 ms の順に短くして、F6 で適用します。追加推論は過去の音声を使うので、その秒数だけ待つ必要はありません。

途切れるときはブロックを一段大きくします。RTF が 1 を超え続けると処理が追いつきません。軽い設定に変えるか、共有中の接続数を減らします。残った遅延は発話の合間に F7 で解消できます。音割れにはまず入出力のゲインを下げてください。

<a id="runtime"></a>
## モデルやデバイスを選べない

- **PTH を追加できない**　Server と同じ PC で登録してください。ONNX で変換する構成では、[PTH 変換の準備](windows-setup.md#pth)も確認しましょう。PyTorch CUDA なら、対応する PTH をそのまま読めます。
- **ランタイムの欄がない、選べない**　選択欄は Hybrid 1.16+ と対応するアプリで使えます。Server の[導入と許可](server-gui.md#runtime)を確認して、Client で F5 を押します。ONNX の声は PyTorch CUDA 単体では使えません。
- **共有中に別の声を選べない**　初めて使う声や設定は、ほかの人が変声中だと準備できないことがあります。みんなが使い終わったら、もう一度試してみてね。
- **CUDA が表示されない**　サービスを止め、Server の「構成」で Hybrid の CUDA 依存関係を確認します。「推論ポリシー」で使う段階に CUDA を許可し、再起動して Client で F5 を押します。
- **別の PC に接続できない**　[LAN の接続先とペアリング](server-gui.md)を確認します。サービスを再起動したら新しい情報でペアリングし、共有する場合は「LAN 共有」を再びオンにします。

<a id="backup"></a>
## 更新前に残すもの

変声と録音を止め、両アプリとサービスを終了してからバックアップします。下記は通常のデスクトップ版の保存先です。データの保存先を変えた場合は Server の「データフォルダー」を確認してください。

| 内容 | 保存先 |
| --- | --- |
| クライアント設定・ショートカット | `Client/config/` |
| 録音 | `Client/recordings/` |
| モデル・インデックス・エンジン設定 | `Server/server/` |
| 共通ウェイト | `Server/resources/pretrain/` |
| Server の表示設定 | `Server/.runtime/server-gui/settings.json` |

エンジンのオフライン移行には個人のモデルや設定は含まれません。新しい PC で動作を確認するまで元のフォルダーを残します。

<a id="feedback"></a>
## 不具合の報告と提案

まずは[同じ症状がないか検索](https://github.com/yomihime/voice-changer/issues?q=is%3Aissue)してみてください。見つからなければ、いちばん近いものをひとつ選んでね。

[不具合](https://github.com/yomihime/voice-changer/issues/new?template=01-bug.yml) · [導入と更新](https://github.com/yomihime/voice-changer/issues/new?template=02-install.yml) · [音のトラブル](https://github.com/yomihime/voice-changer/issues/new?template=03-audio.yml) · [速度と負荷](https://github.com/yomihime/voice-changer/issues/new?template=04-performance.yml) · [提案](https://github.com/yomihime/voice-changer/issues/new?template=05-feature.yml)

音が途切れるときは、相手に届く声と自分のモニターのどちらで起きたかが手がかりになります。遅れが増えるときは、何分くらいで変わったか、RTF やバッファーの値もわかる範囲でどうぞ。

Client 上部の ⓘ または Server の「製品情報」から「診断情報をコピー」を選べます。コピーだけで送信はされません。**投稿は公開されます。** ユーザー名、パス、アドレス、ペアリングコードや鍵は伏せてください。録音やモデルの添付は不要です。
