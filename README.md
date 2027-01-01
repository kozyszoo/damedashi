# damedashi（ダメ出し）

[English](README.en.md)

スライドや Web ページのスクリーンショットに赤入れし、AI コーディングエージェントが読める指摘として出力する、Web ブラウザ連動の CLI ツールです。

![Web ページのボタンを四角で囲んでコメントを書き、AI エージェントが修正した画面を再度確認する様子](docs/assets/demo.gif)

画像上の位置を指定した指摘には、座標と、取得できる場合はその位置にある要素の情報が付きます。Web ページなら CSS セレクタ、PowerPoint なら図形とテキスト、Android アプリなら UI 要素です。エージェントは、この情報をもとに修正箇所を特定できます。

## 特徴

![作った背景、使う流れ、できることの図。画面を撮り、直したい所を囲んで一言書き、位置とコメントのファイルを AI に渡す。直した画面を人が確かめ、「まだ」の指摘はもう一度 AI に頼む](docs/assets/overview.png)

- PowerPoint や Word などの Office 文書、PDF、Markdown、画像、Web ページ、macOS のウィンドウ、Android、iOS シミュレーターの画面に対応
- ブラウザ上で、四角・矢印・テキストによる赤入れが可能
- 指摘を Markdown と JSON で出力
- 次回以降のレビューで、前回の指摘が修正されたかを確認
- 指摘から得たルールを、エージェント向けの `SKILL.md` として蓄積

## クイックスタート

AI エージェントに次の文をそのまま渡すと、導入から動作確認までを任せられます。自分で入れる場合は、[インストール](#インストール)の手順に進んでください。

```text
このプロジェクトで damedashi を使えるように導入してください。
手順は https://github.com/kozyszoo/damedashi の README の「インストール」に従ってください。

1. macOS または Linux で、Python 3.11 以上、Git、APM（https://github.com/microsoft/apm）が使えるかを確かめる。足りないものがあれば、入れる前に私に確認する。
2. 仮想環境に damedashi を入れ、Playwright で Chromium を入れる。
3. 仮想環境の外でも damedashi コマンドを使えるように、PATH の通ったユーザー用フォルダ（~/.local/bin など）へシンボリックリンクを置く。既存のファイルの上書きや PATH の設定変更が必要なら、先に私に確認する。
4. このプロジェクトのルートで、今使っているエージェント向けの APM コマンドを実行し、スキルを追加する。
5. damedashi doctor を実行し、撮影できる対象と、足りないツールを私に伝える。
6. 動作確認として https://example.com を damedashi request で撮影し、表示された赤入れ画面の URL を私に渡す。
```

導入が済んだら、「index.html に赤入れしたい」のように頼むと、エージェントが赤入れ画面の URL を返します。追加したスキルをエージェントが認識しないときは、エージェントを開き直してください。

## 動作環境

- macOS または Linux
- Python 3.11 以上
- Git

撮影する対象に応じて、次のツールが必要です。そろっているかは、インストール後に `damedashi doctor` で確認できます。

| 対象 | 必要なツール |
|---|---|
| PDF、Markdown | [Poppler](https://poppler.freedesktop.org/) |
| Office 文書（PowerPoint を含む） | [LibreOffice](https://www.libreoffice.org/)、Poppler |
| macOS のウィンドウ | `pyobjc-framework-Quartz` |
| Android | `adb` |
| iOS シミュレーター | Xcode |

## インストール

### 1. damedashi を入れる

先に、`python3` のバージョンが 3.11 以上かを確かめます。

```sh
python3 --version
```

3.11 より古い場合（macOS に付属する Python は 3.9 のことがあります）は、3.11 以上の Python を入れて、次の1行目の `python3` を `python3.13` のようにバージョン付きの名前に置き換えてください。

```sh
python3 -m venv ~/.venv-damedashi
source ~/.venv-damedashi/bin/activate
pip install "damedashi[web,markdown] @ git+https://github.com/kozyszoo/damedashi.git"
playwright install chromium
```

### 2. エージェントのスキルを入れる

[スキル](skills/damedashi/SKILL.md)を入れると、AI エージェントが赤入れの依頼から修正、記録までを進めます。[APM](https://github.com/microsoft/apm) で、使うエージェントに合わせて追加します。

```sh
# Claude Code
apm install kozyszoo/damedashi/skills/damedashi --target claude

# Codex
apm install kozyszoo/damedashi/skills/damedashi --target codex

# Antigravity
apm install kozyszoo/damedashi/skills/damedashi --target antigravity

# GitHub Copilot
apm install kozyszoo/damedashi/skills/damedashi --target copilot
```

Codex と Antigravity は、Web ページの赤入れを受け取って修正し、再確認するまでの動作を確認しています。GitHub Copilot は、コマンドでスキルが追加されることだけを確認しており、赤入れの動作は未検証です。

## 使い方

### 1. レビューを開始する

```sh
damedashi request slides.pptx
```

スクリーンショットを撮影し、赤入れ画面の URL を出力します。URL をブラウザで開き、指摘を書き込んで送信してください。

> [!WARNING]
> URL にはサインイン用のコードが含まれます。ログやチャットに貼り付けたり、他の人に共有したりしないでください。

ローカルの開発サーバーを撮影する場合は、`--allow-local` を付けます。

```sh
damedashi request http://localhost:3000 --allow-local
```

### 2. 指摘を受け取る

`request` が出力した `id` を指定します。

```sh
damedashi receive <id> --wait
```

送信が完了すると、`review.md` のパスが出力されます。このファイルを AI エージェントに渡して修正を依頼します。

```markdown
## #1（1ページ・四角・必須）
- コメント: ボタンの色が薄く、押せることがわかりにくい
- 位置(px): (42, 253) → (268, 359)
- 要素: id=button.reserve-button name=button (index.html [desktop]) 席を予約する
```

上の例は一部を省略しています。実際の `review.md` には、元のファイルのパスと、囲んだ範囲にある文字も入ります。同じフォルダには、JSON 形式の `review.json`（[スキーマ](docs/review-schema.md)）と、指摘箇所を描き込んだ画像も出力されます。

前回の指摘を未修正として再度開くと、前回の座標がそのまま使われます。画像のサイズが変わった場合は描き直してください。

ファイルを撮影した場合、出力先は元のファイルと同じ階層の `reviews/` です。元のファイルが共有フォルダや同期フォルダにある場合は、`request` の `--out <dir>` で別の保存先を指定してください。

### 3. 対応内容を記録する

`receive` が出力した `round_dir` を指定して、記録用のテンプレートを作成します。

```sh
damedashi learn template <round_dir> > res.json
```

各指摘の `done` に対応内容を書き、今後も適用するルールは `rule` に、今回だけの対応は `oneoff` にその理由を書きます。赤入れ画面で「今後も守る」を選んだ指摘には、`rule` が必要です。

```json
{
  "items": [
    {
      "id": 1,
      "action": "fixed",
      "done": "ボタンの背景色を濃くした",
      "rule": { "new": "ボタンは背景との明度差を確保する" }
    }
  ],
  "overall_rules": []
}
```

既存のルールに該当する場合は、`"rule": "R001"` のように ID を指定します。記入後、次のコマンドで記録します。

```sh
damedashi learn record <round_dir> res.json
```

ルールは、スライド・文書・画面の種類ごとに `SKILL.md` へ出力されます。2 回以上のレビューで適用したルールと、「今後も守る」を選んだルールは「確定」、それ以外は「候補」に分類されます。

ルールを残さずに完了する場合は、代わりに `damedashi done <id>` を実行します。その他のコマンドは `damedashi --help` で確認できます。

## 設定

| 環境変数 | 説明 |
|---|---|
| `DAMEDASHI_LANG` | 出力の言語。`ja`（デフォルト）または `en` |
| `DAMEDASHI_PORT` | サーバーのポート番号。デフォルトは `4331` |
| `DAMEDASHI_HOME` | データの保存先。デフォルトは `$XDG_DATA_HOME/damedashi`、`XDG_DATA_HOME` が未設定の場合は `~/.local/share/damedashi` |
| `DAMEDASHI_RULES_DIR` | ルール（`SKILL.md`）の保存先。デフォルトは `DAMEDASHI_HOME` の `rules/` |
| `DAMEDASHI_PUBLIC_URL` | リバースプロキシ経由で別の端末から使う場合の公開 URL |

## セキュリティ

サーバーは `127.0.0.1` でのみ待ち受けます。Web ページの撮影時には、プライベートアドレスへのアクセスをデフォルトで遮断します。

サインインの仕組みと既知の制限は[セキュリティに関する注意事項](docs/security.md)、想定する脅威は[脅威モデル](docs/threat-model.md)を参照してください。[Releases](https://github.com/kozyszoo/damedashi/releases) の wheel を使う場合は、[署名の検証手順](docs/release.md#確かめ方)を参照してください。脆弱性を見つけた場合は、[SECURITY.md](SECURITY.md) の手順で報告してください。

## 共同レビューへのカスタマイズ

公開版は、手元のパソコンで動かすセルフレビュー専用のツールです。複数人で使えるようにカスタマイズすれば、Web 上で共同レビューをしたり、制作物の納品先にレビューを依頼したりすることもできます。公開版のサインインは1人用のため、赤入れ画面の URL はほかの人に渡さないでください。

## コントリビューション

Issue と Pull Request を受け付けています。開発環境の構築方法は [CONTRIBUTING.md](CONTRIBUTING.md) を参照してください。

## ライセンス

[Apache License 2.0](LICENSE)
