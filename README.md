# damedashi（ダメ出し）

スライド・PDF・Web ページ・アプリの画面に、四角・矢印・文字で赤入れ（ダメ出し）すると、場所つきの指摘として AI コーディングエージェントに渡せる道具です。
指摘には、その場所にある文字や要素（スライドの図形、Web の要素のセレクタ、Android の部品）が付きます。

English: [README.en.md](README.en.md)

![Web ページのボタンを四角で囲んでコメントを書くと、要素の CSS セレクタ付きで review.md に入り、AI エージェントが直したあと、撮り直した画面で直ったかを確認する様子](docs/assets/demo.gif)

状態: v0.1（初回リリース）。PyPI にはまだ公開していないため、GitHub の [Releases](https://github.com/kozyszoo/damedashi/releases) からインストールします。

## 何ができるか

- 撮る: pptx・PDF・Word などの Office 文書・Markdown・画像・Web ページ（ローカルの dev サーバーを含む）・Mac のウィンドウ・Android・iOS シミュレーター
- 赤入れする: ブラウザ上で、四角・矢印・文字による赤入れやページ全体への指摘ができます。スマホでも使えます
- 渡す: `out/review.md`（エージェントが読む指摘の一覧）と `out/review.json`（[スキーマ](docs/review-schema.md)）、印を描いた画像と切り抜き
- 覚える: 指摘への対応を記録すると、繰り返し言われたことが「直し方の決まり」（SKILL.md）になります

## インストール

Releases から `damedashi-0.1.0-py3-none-any.whl` と、同じリリースのほかのファイルをダウンロードします。[docs/release.md](docs/release.md) の手順で署名を検証してからインストールしてください。

```sh
python3 -m venv ~/.venv-damedashi
~/.venv-damedashi/bin/pip install "./damedashi-0.1.0-py3-none-any.whl[web,markdown]"
~/.venv-damedashi/bin/playwright install chromium     # Web ページと Markdown を撮るときに使うブラウザ
export PATH="$HOME/.venv-damedashi/bin:$PATH"
```

## 使い方

```sh
damedashi doctor                     # 撮るのに要るもの（Office 文書は LibreOffice、PDF は Poppler）がそろっているかを見る
damedashi request slides.pptx        # 撮って、赤入れの画面へのリンクを出す（1回だけ・10分有効）
damedashi receive <id> --wait        # 送信されたら out/review.md の場所を出す
damedashi learn template <回のフォルダ> > res.json
# res.json の各指摘に done（何をしたか）を書き、rule か oneoff のどちらかを埋めてから記録する
#   新しい決まり: "rule": {"new": "見出しは左揃えにする"}　既にある決まり: "rule": "R001"
#   一度きり: "oneoff": "この資料だけの事情"（「今後も守る」が付いた指摘には使えない）
damedashi learn record <回のフォルダ> res.json
```

ファイルを撮ると、撮った画像と指摘は元のファイルの隣の `reviews/` に入ります。元のファイルが共有フォルダや同期フォルダにあるときは、`--out <フォルダ>` で別の場所を指定してください。

## 安全のための決まり

- サーバーは 127.0.0.1 のみで待ち受けます。別の端末から使うときは、自分でリバースプロキシを用意して `DAMEDASHI_PUBLIC_URL` を設定してください。
- リンクに付くコードは、1回だけ・10分のあいだ使えるサインイン用の秘密です。開くとブラウザに HttpOnly のクッキーが入り、URL からコードが消えます。最初に開いた人が30日間のセッションを得て、自分の依頼をすべて見られるので、リンクは人に渡さず、ログやチャットに貼らないでください。全部のセッションと未使用のコードは `damedashi logout --all` で消せます。
- Web ページを撮るとき、プライベートなアドレス（社内・ループバック・クラウドのメタデータ）へのアクセスは、接続前に遮断します。自分の dev サーバー（例 `http://localhost:3000`）を撮るときは `--allow-local` を付けます。許すのは渡した URL のホストとポートだけで、クラウドのメタデータのアドレスは付けても許しません。リダイレクトも、たどる先を1段ずつ接続前に確認する仕組みです。
- 赤入れの画面から受け取るのは座標と文字だけです。画像はサーバー側で元の画像に描き直します。

### 分かっている限界

- Web を撮るとき、名前解決の結果をブラウザの接続先に固定していません。DNS の答えが途中で変わる攻撃（DNS リバインディング）は完全には防げません。
- リダイレクトは、damedashi が先にたどって確かめたあと、ブラウザがもう一度たどります。2回目に別の先へ転送された場合は、接続のあとで分かるので、その撮影を捨てます。
- サインインのクッキーはポートで分かれません。同じ 127.0.0.1 で動く別のサービスにも送られることがあります。
- ローカルの HTML を撮るとき、そのページからは同じフォルダの中の Web の素材（html・css・js・画像・フォント・動画）が読めます。隠しファイルと、それ以外の種類のファイル（.md・.json・.env など）は読めません。見せたくないファイルは、撮るページと別のフォルダに置いてください。
- 前の回の指摘を「まだ」にして開き直すとき、位置は前の回の画像の座標をそのまま使います。画像の大きさが変わった回では位置がずれるので、描き直してください。

対応 OS は macOS と Linux です（Windows は対象外）。Python 3.11 以上が必要です。

配布物（GitHub の Releases に置くファイル）には Sigstore の署名と SBOM（部品表）を付けます。確かめ方は [docs/release.md](docs/release.md) にあります。

脆弱性の報告は [SECURITY.md](SECURITY.md)、何を守り何を守らないかは [docs/threat-model.md](docs/threat-model.md)、手伝い方は [CONTRIBUTING.md](CONTRIBUTING.md) にあります。

License: Apache-2.0
