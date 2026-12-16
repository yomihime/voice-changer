# v0.1.0-alpha.1 の配布準備

[リリースノート](alpha-notes.md) · [配布方針](release-plan.md) · [更新と復旧](../updates-reference.md) · [初回セットアップ](../windows-setup.md)

## ローカルで作成

Windows x64 で Visual Studio の C++ ビルドツール、CMake、Ninja とプロジェクトの `.venv` を用意する。`Build.bat -Alpha` は初回の未署名版専用。タグの作成、アップロード、公開は行わない。

### 新しい作業環境での準備

1. 配布対象の親コミットをチェックアウトし、リポジトリのルートで `git submodule update --init client/frontend hybrid` を実行する。Client と Hybrid は親が指定したコミットを使う。
2. [Windows のビルド環境](../windows-reference.md)を準備する。Server の同梱ファイルは `.venv` から選ぶ。Host の依存関係、psutil、間接依存の版は [パッケージ作成処理](../../scripts/build_native_server.py) と各ロックファイルに合わせる。
3. CMake を使える PowerShell で以下を実行する。Server のビルドが Client より先に始まるため、共通の JSON ヘッダーを先に用意する。初回は Client の固定依存もダウンロードし、SHA-256 を照合する。

```powershell
cmake "-DVC_DEPS=$($PWD.Path)/.runtime/native-deps" -DVC_GUI=ON -P client/frontend/native/cmake/Dependencies.cmake
.\Build.bat -Alpha
```

### 検証

生成先は `dist/windows-日時/`。再検査には `.venv\Scripts\python.exe scripts\alpha.py verify <出力先>` を使う。ビルド時は親と両サブモジュールのコミット、公開日時、使用したツールの版を控える。公開するのは検査した ZIP そのものと一覧、チェックサムに限る。

- 確認するものは Desktop、Client、Server、Hybrid 1.15.0、RVC Official 1.2.0、VCC Legacy 1.2.0、desktop.json と SHA256SUMS。大容量の環境、音声モデル、公式 Beatrice DLL は含めない。
- Client はライセンスと THIRD-PARTY-NOTICES、Server は Native-Notices と各依存パッケージのライセンス、各エンジンは LICENSE と LICENSE-NOTICE を同梱する。RVC 上流のコードを含むパッケージは third_party/rvc/LICENSE も保持する。追加取得するモデルや依存関係は各配布元の条件を確認する。
- 配布前に新しいフォルダーで起動、Python と uv の設定、軽量版 Hybrid、PTH 変換、更新中断後の復旧を確認する。未署名のため、取得元とハッシュを確認する。

## ビルド場所の選択

初回はローカルで作成し、別の書き込み可能なフォルダーで検証する。[Windows ビルド環境のテンプレート](../../.github/workflows/windows-alpha.yml.disabled) は環境を保守するための資料で、拡張子を `.disabled` とし、起動条件は定義しない。手動実行、アップロード、公開の設定も含まない。

## 公開時の順序

1. 親リポジトリの `v0.1.0-alpha.1` に検証済みのファイルだけを配置し、Pre-release として公開する。ZIP の基点は `https://github.com/yomihime/voice-changer/releases/download/v0.1.0-alpha.1/`。最初の一覧を Legacy の参照用に保存する。
2. 公開 URL から ZIP を取得し、サイズと SHA-256 を確認する。最後に親リポジトリの `updates` ブランチで `alpha/windows-x64/desktop.json` だけを更新する。固定 URL は `https://raw.githubusercontent.com/yomihime/voice-changer/updates/alpha/windows-x64/desktop.json`。
3. 固定 URL と実際のアプリで取得を再確認する。初回以降の変更には新しい版と配布番号を使用し、過去の ZIP は上書きしない。

## 公開日時

更新一覧、各コンポーネント、アプリ同梱の `desktop-app.json` は `publishedAt` に Unix 時間（秒）を記録する。日時を指定する場合はビルド前に `VC_DESKTOP_PUBLISHED_AT` を設定する。省略時はパッケージ生成時刻を使用する。

更新一覧に有効期限はなく、旧形式の `expires` は無視する。再利用したコンポーネントの公開日時は変わらない。Client と Server はそれぞれインストール済みの版の公開日を現地時間で製品情報に表示する。日時のない旧版はバージョンのみ表示する。更新順序は従来どおり配布番号で判定する。
