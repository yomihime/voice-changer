# Beta 1 の配布準備

[変更点](beta1-notes.md) · [更新と復旧](../updates-reference.md)

Windows x64、`v0.2.0-beta`、配布番号 3。公開先は親リポジトリの Pre-release。Desktop、Client、Server、Hybrid 1.16.0 の ZIP と `desktop.json`、`SHA256SUMS` のみを使用します。Legacy と Official は Alpha 1 の URL と公開日時を引き継ぎます。

## 公開前の確認

Alpha 1 のオリジナルの `desktop.json` と Legacy・Official の 2 つの ZIP を同じディレクトリに用意します。検証には公開鍵だけを使います。

```powershell
.venv\Scripts\python.exe -B scripts\release.py <出力先> --previous <Alphaのディレクトリ>\desktop.json
```

- 新しいフォルダーに展開し、初回起動、依存関係の導入、モデルの読み込み、音声変換を確認します。未署名の Alpha に直接上書きしないでください。
- 更新一覧とアプリの情報に署名します。Windows の実行ファイルへのコード署名は行いません。署名鍵はリポジトリ外に保管します。Windows DPAPI で保護した鍵は元のユーザープロファイルに依存します。
- 公開時は 6 ファイルを配置してから取得とハッシュを再確認し、最後に `updates` ブランチの `preview/windows-x64/desktop.json` と各言語の README のダウンロード先を更新します。Alpha の一覧には変更を加えません。
