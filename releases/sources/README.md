# VCClient のソース一覧

デスクトップのバージョンをひとつ選ぶと、そのときの Server、Client、Hybrid の組み合わせがわかります。各リポジトリのタグとコミット、配布時の更新一覧の SHA-256、各エンジンの参照先を記録しています。教材はアプリのビルドに含まれません。

| Desktop / Server | Client | Hybrid | 配布時の更新一覧 |
| --- | --- | --- | --- |
| [v1.0.0-rc.3](v1.0.0-rc.3.json) | v1.0.0-rc.3 | v1.19.0-rc.1 | 8 |
| [v1.0.0-rc.2](v1.0.0-rc.2.json) | v1.0.0-rc.2 | v1.18.0-rc.2 | 7 |
| [v1.0.0-rc.1](v1.0.0-rc.1.json) | v1.0.0-rc.1 | v1.18.0-rc.1 | 6 |
| [v0.4.0-beta](v0.4.0-beta.json) | v0.4.0-beta | v1.17.0 | 5 |
| [v0.3.0-beta](v0.3.0-beta.json) | v0.3.0-beta | v1.16.0 | 4 |
| [v0.2.0-beta](v0.2.0-beta.json) | v0.2.0-beta | v1.16.0 | 3 |
| [v0.1.0-alpha.1](v0.1.0-alpha.1.json) | v0.1.0-alpha.1 | v1.15.0 | 2 |

## 手元でビルドする

[Windows の開発環境](../../docs/windows-reference.md)を準備し、最新の主リポジトリで実行してください。初回は `git submodule update --init client/frontend hybrid` でソースを取得します。

```bat
Build.bat
Build.bat -Latest
Build.bat -Tag v1.0.0-rc.2
```

- 引数なしでは作業中のファイルを使います。
- `-Latest` は主リポジトリの master と各サブモジュールの設定ブランチを origin から取得します。取得したコミットを固定してからビルドします。
- `-Tag` はこのフォルダの一覧を使います。足りないタグは origin から取得し、タグとコミットが一致しなければ停止します。過去のタグにチェックアウトする必要はありません。

後者の 2 通りは末尾に `-DryRun` を付けてリビジョンだけ確認できます。作業中のソースや設定を切り替えず、一時フォルダでコンパイルし、結果を `dist/snapshot-windows-*/` に保存します。配布時のソースから作るローカル版です。現在のビルド環境を使い、配布用の署名鍵は使いません。生成日時、署名やバイナリのハッシュは配布物と異なります。元の ZIP が必要なら [Releases](https://github.com/yomihime/voice-changer/releases) から入手できます。

## リリースを保守する

1. Client と Hybrid の採用コミットを主リポジトリに記録し、クリーンな状態で通常の `Release.bat ... --build` を実行します。ビルド前後で各リビジョンと作業ツリーを確認し、出力ディレクトリの隣に `*.sources.json` を残します。
2. `Release.bat ... --verify <出力先> --stage <新しいフォルダ>` で配布内容と記録を照合します。主リポジトリの配布用フォルダに `source-manifest.json` とそのハッシュを含む SHA256SUMS が入ります。Hybrid 単独更新ではデスクトップ版の記録を変更しません。
3. 検証後に下記のコマンドで不足しているタグを確認します。`--apply` を付けた場合だけ各リポジトリにローカルタグを作ります。既存のタグは移動しません。タグのプッシュと公開は別の操作です。

```bat
.venv\Scripts\python.exe -B scripts\source_manifest.py tags <source-manifest.json>
.venv\Scripts\python.exe -B scripts\source_manifest.py tags <source-manifest.json> --apply
```

4. 公開したら各リポジトリのタグと主リポジトリの origin/updates を取得します。次のコマンドで、公開済みの更新一覧に基づきこのフォルダに未収録のバージョンを追加し、再照合できます。追加した JSON は次のドキュメント更新でコミットしてください。

```bat
.venv\Scripts\python.exe -B scripts\source_manifest.py history
.venv\Scripts\python.exe -B scripts\source_manifest.py check
```

Alpha 1 は既知の SHA-256、Beta 1 以降は署名を確認します。過去の記録は公開タグの Git サブモジュール参照と更新一覧から復元したものです。公開時の未コミット変更やツールチェーンまでは復元できません。
