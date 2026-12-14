# 既存 Server 用 UI

`client/frontend/` 以外の `client/` は、上流追跡ブランチの
`d8ef15799470193f7c8176ef471245753a656626` と同じ内容に戻しました。
`client/demo/` と `client/lib/` の独自 UI、バックエンド選択、F0 設定、
依存関係・型・ビルド修正は撤回し、fork の `client/desktop/` Electron シェルは撤去しました。

互換 UI は既存の `/info` / `/update_settings` Server 用です。インストールと
パッケージ作成では、上流の配布済み `client/demo/dist/` を `.runtime/frontend/` に
コピーします。旧 demo/lib の npm インストールや再ビルドは行いません。
更新時の以前の出力は `.runtime/frontend-backup-*` に保持します。
既存の Electron ランタイム、プロファイル、モデルは自動削除しません。

Server の Legacy / Official バックエンドと API は維持しますが、上流 UI に
fork 専用の選択コントロールはありません。

[C++ 版](https://github.com/yomihime/voice-changer-client/blob/6bd097ec25dc793af737a8b62fa255a5ab3a9b8c/native/README.md) はローカル Host または [LAN 用の HTTPS 入口](windows-setup.md#native-lan)に接続します。
[Tauri 版](https://github.com/yomihime/voice-changer-client/blob/6bd097ec25dc793af737a8b62fa255a5ab3a9b8c/TAURI.md) は 2.x API と既存 VCC に対応し、
既存 VCC との接続には `LegacyVccAdapter` を使用します。
