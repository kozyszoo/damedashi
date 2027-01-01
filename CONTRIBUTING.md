# コントリビューションガイド（Contributing）

Issue・プルリクエストは日本語でも英語でもかまいません。Japanese or English, either is fine.

## 開発の準備

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[web,markdown]"
.venv/bin/python -m playwright install chromium     # システムの Chrome を使うなら不要（DAMEDASHI_BROWSER_CHANNEL=chrome）
.venv/bin/python -m unittest discover -s tests
```

Windows では `.venv/bin/` を `.venv\Scripts\` に読み替えてください。

ブラウザを使うテストは、Playwright のブラウザが無いとスキップされます。

## 決まり

- 依存の向きは cli → server → review → store → config。capture と learn は store と config だけを使います。逆向きの import を足さないでください。
- 画面（`src/damedashi/web/`）にインラインの `<script>` と `style=""` を書かないでください（CSP で止まります）。
- 画面から受け取る値は、サーバー側で必ず検証します。画像の描画もサーバー側の処理です。
- 利用者に見える文言は `i18n.py` に日本語と英語の両方を書きます。コードの識別子・コメント・`--help` は英語です。
- 撮影で新しい通信経路を追加するときは、`netpolicy.py` の判定を必ず通し、`tests/test_capture.py` にテストを足してください。
- 秘密の値（トークン・鍵・メールアドレス）をコード・テスト・コミットに入れないでください。CI で gitleaks が走ります。
- CI とリリースで使うツールは、hash 付きで固定したファイル（`.github/requirements/` の `ci.txt`・`tools.txt`・`sign.txt`）からインストールします。バージョンを更新するときは、各ファイルの先頭にあるコマンドで作り直してください（`ci.txt` は `pyproject.toml` から作ります）。リリースの手順は [docs/release.md](docs/release.md) です。
