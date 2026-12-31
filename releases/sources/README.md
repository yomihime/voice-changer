# Voice Changer のソース一覧

デスクトップのバージョンをひとつ選ぶと、そのときの Server、Client、Hybrid の組み合わせがわかります。各リポジトリのタグとコミット、配布時の更新一覧の SHA-256、各エンジンの参照先を記録しています。教材はアプリのビルドに含まれません。

| Desktop / Server | Client | Hybrid | 配布時の更新一覧 |
| --- | --- | --- | --- |
| [v1.1.0](v1.1.0.json) | v1.1.0 | v1.20.0 | Stable 2 / 2 / 2 |
| [v1.0.0](v1.0.0.json) | v1.0.0 | v1.19.0 | Stable 1 / 1 / 1 |
| [v1.0.0-rc.4](v1.0.0-rc.4.json) | v1.0.0-rc.4 | v1.19.0-rc.2 | 9 |
| [v1.0.0-rc.3](v1.0.0-rc.3.json) | v1.0.0-rc.3 | v1.19.0-rc.1 | 8 |
| [v1.0.0-rc.2](v1.0.0-rc.2.json) | v1.0.0-rc.2 | v1.18.0-rc.2 | 7 |
| [v1.0.0-rc.1](v1.0.0-rc.1.json) | v1.0.0-rc.1 | v1.18.0-rc.1 | 6 |
| [v0.4.0-beta](v0.4.0-beta.json) | v0.4.0-beta | v1.17.0 | 5 |
| [v0.3.0-beta](v0.3.0-beta.json) | v0.3.0-beta | v1.16.0 | 4 |
| [v0.2.0-beta](v0.2.0-beta.json) | v0.2.0-beta | v1.16.0 | 3 |
| [v0.1.0-alpha.1](v0.1.0-alpha.1.json) | v0.1.0-alpha.1 | v1.15.0 | 2 |

正式版では、Server・Client・Hybrid がそれぞれ署名付きの更新一覧を持ちます。表の Stable 欄はこの順の通し番号です。[1.1.0](catalogs/v1.1.0/) と [1.0.0](catalogs/v1.0.0/) の配布時の一覧は、各リポジトリの最新の一覧が更新されたあとも確認できます。RC 以前の数字は共通の Preview 一覧の通し番号です。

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

## 正式版を配布する

初回は Client と Hybrid の採用コミットを主リポジトリに記録し、Hybrid の VERSION と必要なバージョンを確認してから、クリーンな環境でまとめてビルドします。署名鍵はリポジトリの外に置きます。以下は 1.0.0 の例です。これらの操作で公開やブランチの変更は行われません。

```bat
Release.bat stable all --version 1.0.0 --build dist\first --notes "初回リリース"
Release.bat stable all --version 1.0.0 --verify dist\first --stage dist\stage
.venv\Scripts\python.exe -B scripts\source_manifest.py tags dist\first\voice-changer\source-manifest.json
```

各リポジトリのタグとコミットを確認します。最後のコマンドに `--apply` を付けると、不足しているローカルタグだけを作成します。既存のタグは移動しません。

| 配布先 | 既定ブランチ | 管理するもの |
| --- | --- | --- |
| voice-changer | master | Server、VCC、RVC Official、初回展開用の Desktop |
| voice-changer-client | main | Client |
| voice-changer-hybrid | main | Hybrid |

各リポジトリの `vX.Y.Z` フォルダーの中身を該当する Release に配置し、取得と検証ができてから、同じ署名済み `manifest.json` を既定ブランチの `releases/windows-x64/stable.json` に反映します。連番はリポジトリごとに独立しています。公開後に三つのタグを取得し、次の手順で組み合わせを保存します。`history` に渡すのはステージング前のビルド先です。

```bat
.venv\Scripts\python.exe -B scripts\source_manifest.py history dist\first
.venv\Scripts\python.exe -B scripts\source_manifest.py check
```

追加された `v*.json` と `catalogs/` の対応するスナップショットを一緒に保存します。過去の Alpha 1 は既知の SHA-256、Beta 以降は署名を使って照合します。確認に旧配布用ブランチや以前の ZIP は不要です。

### 複数のアプリを更新する

前回の 3 つの署名済み一覧を `--baseline` の下にそれぞれ保存します。更新はアプリごとに行うため、旧 Client と旧 Server の少なくとも片方から更新を始められる組み合わせにします。Hybrid だけに新しい両アプリが必要なら、`--engine-floor` で対象のエンジン、最低 Client バージョン、最低 Server バージョンを指定します。ビルド時と検証時に同じ条件を渡してください。

```bat
Release.bat stable all --version 1.1.0 --baseline dist\stage --engine-floor rvc-hybrid 1.1.0 1.1.0 --build dist\next-build --notes "Desktop 1.1.0 / Hybrid 1.20.0"
Release.bat stable all --version 1.1.0 --baseline dist\stage --engine-floor rvc-hybrid 1.1.0 1.1.0 --verify dist\next-build --stage dist\next-stage
```

`--build` では `--published-at` に公開予定日時を Unix 秒で指定できます。省略するとビルド時刻が入ります。この指定は「バージョン情報」と署名済み一覧の日時に使われ、公開操作は行いません。

### 単体で更新する

前回の配布先から対象リポジトリの `releases/windows-x64/stable.json` を取り、`--baseline` の下にリポジトリ名から始まるパスで保存します。対象が Hybrid の場合は `hybrid/VERSION` を先に更新してください。例では Client と Server がともに 1.1.0 以上で使える版を追加します。

```bat
Release.bat stable hybrid --baseline dist\stage --min-server 1.1.0 --min-client 1.1.0 --build dist\engine --notes "Hybrid 更新"
Release.bat stable hybrid --baseline dist\stage --min-server 1.1.0 --min-client 1.1.0 --verify dist\engine --stage dist\next
```

アプリ単体では `stable client --version X.Y.Z` または `stable server --version X.Y.Z` を指定します。表示されたコミットに配布タグを付け、対象の一覧だけを更新します。前回の正式版がある場合は、必ず最新の署名済み一覧を基準にしてください。単体更新で既存の Desktop のソース記録を書き換える必要はありません。
