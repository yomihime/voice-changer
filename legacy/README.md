# 旧ツール

Windows 版の通常起動は親ディレクトリの [Start.bat](../Start.bat)、配布物の作成は [Build.bat](../Build.bat) を使用します。このディレクトリのツールは通常の起動やパッケージ作成には使用しません。

| 場所 | 内容 |
| --- | --- |
| `docker/`、`docker_vcclient/`、`docker_folder/` | 旧コンテナ定義とマウント先 |
| `docker_trainer/`、`trainer/` | 旧トレーニング環境と作業ディレクトリ |
| `script/` | 旧 Docker イメージの配布スクリプト |
| `start*.sh` | コンテナ用の起動例 |
| [recorder/](recorder/README.md) | 保守対象外の録音ツールと旧サイト |

シェルスクリプトは作業ディレクトリを基準にデータを参照します。過去の手順で「リポジトリのルート」とある場合、この構成では `legacy/` に相当します。以前から利用していた環境では、実行前にボリュームの参照先を確認してください。旧イメージの取得先、学習、公開手順の動作は今回の Windows 版の検証範囲外です。

当時の操作例は [旧チュートリアル](../docs/archive/tutorials/README.md) にあります。
