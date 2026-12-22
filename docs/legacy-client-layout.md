# 既存 Server 用 UI

ブラウザから既存の Server を使う場合は、上流版の配布済み UI とライセンスを
`client/demo/dist/` に収録しています。セットアップ時に `.runtime/frontend/` にコピーし、
更新前の出力は `.runtime/frontend-backup-*` に保存します。
[当時のソース](https://github.com/yomihime/voice-changer/tree/d8ef15799470193f7c8176ef471245753a656626/client)を再ビルドする必要はありません。

Server の Legacy / Official バックエンドと API は維持しますが、上流 UI に
fork 専用の選択コントロールはありません。

[C++ 版](https://github.com/yomihime/voice-changer-client/blob/e83e1e6e58771c28fe3843c3f3d258209b71355b/native/README.md) はローカル Host または [LAN 用の HTTPS 入口](windows-setup.md#native-lan)に接続します。
[Tauri 版](https://github.com/yomihime/voice-changer-client/blob/e83e1e6e58771c28fe3843c3f3d258209b71355b/TAURI.md) は 2.x API と既存 VCC に対応し、
既存 VCC との接続には `LegacyVccAdapter` を使用します。
