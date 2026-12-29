# リリースと配布物の確かめ方

GitHub の Releases に置くファイルには、Sigstore の署名と SBOM（部品表。含まれるパッケージとバージョンの一覧）を付けます。PyPI にはまだ公開していません。

## 配布ファイル

1つのリリースに、次の8つを置きます。

- wheel（`damedashi-X.Y.Z-py3-none-any.whl`）と sdist（`damedashi-X.Y.Z.tar.gz`）
- SBOM（`damedashi-X.Y.Z.cdx.json`、CycloneDX 1.6 の JSON）
- `SHA256SUMS`（上の3つのハッシュ値）
- 上の4つそれぞれの署名（`<ファイル名>.sigstore.json`）

SBOM に載るのは、リリースのときに CI で確かめた組み合わせです。wheel と、`.github/requirements/ci.txt` で固定した依存パッケージ（extras の `web` と `markdown` を含む）が入ります。利用者が `pip install` で入れる依存パッケージのバージョンは、`pyproject.toml` の範囲の中で変わることがあります。Playwright が別途ダウンロードするブラウザ本体は載りません。

## 確かめ方

8つのファイルを同じフォルダに置き、そこで次のコマンドを実行します。`X.Y.Z` は確認するバージョンに、`COMMIT` はそのタグが指す commit の SHA に置き換えてください。commit の SHA は、GitHub のタグのページか、clone した中での `git rev-parse 'vX.Y.Z^{commit}'` で調べられます。検証用の環境（`~/.venv-sigstore`）は、配布ファイルのフォルダとは別の場所に作ります。

```sh
python3 -m venv ~/.venv-sigstore
~/.venv-sigstore/bin/pip install 'sigstore==4.6.0'
~/.venv-sigstore/bin/python -I -m sigstore verify github \
  --cert-identity https://github.com/kozyszoo/damedashi/.github/workflows/release.yml@refs/tags/vX.Y.Z \
  --repository kozyszoo/damedashi --trigger push --sha COMMIT \
  damedashi-X.Y.Z-py3-none-any.whl damedashi-X.Y.Z.tar.gz damedashi-X.Y.Z.cdx.json SHA256SUMS \
  && shasum -a 256 -c SHA256SUMS \
  && echo "verified"
```

Linux では `shasum -a 256 -c` の代わりに `sha256sum -c` を使います。最後に `verified` と出たときだけ、ファイルを使ってください。

署名で確かめられるのは、指定したタグと commit で動いたこのリポジトリの `release.yml` が署名したこと、そして署名のあとにファイルが変わっていないことです。中身が安全かどうかまでは保証しません。

## リリースの手順（メンテナ向け）

1. バージョンを上げます。`pyproject.toml` の `version` と `src/damedashi/__init__.py` の `__version__` の両方を、同じ値にそろえてください。
2. 手元で配布物をビルドして確認します。禁止語のリストは手元にしかないので、禁止語の検査は CI では行わず、ここと手順 6 で行います。

   ```sh
   DAMEDASHI_DENYLIST=~/.config/damedashi-oss/denylist.txt PYTHON=.venv/bin/python \
     scripts/release_build.sh "$(mktemp -d)/release" vX.Y.Z
   ```

   `release_build.sh` の中身は次のとおりです。

   - バージョンとタグが一致しているかを確かめる
   - `scripts/check_dist.py` で1回だけビルドし、中身を確かめたファイルを残す
   - wheel が求める依存（extras を含む）を、固定した依存がすべて満たしているかを確かめる
   - wheel と固定した依存だけを入れた環境から SBOM を作り、その環境の中身と一致するかを確かめる
   - wheel と sdist を展開して gitleaks と禁止語で調べる（`scripts/scan_release.sh`）
   - `SHA256SUMS` を書く

   gitleaks が PATH にあり、`.github/requirements/tools.txt` のツールがインストールされている必要があります。
3. 変更を commit して main へ push し、CI が通るのを待ちます。控えるのは、この commit の SHA です（`COMMIT=$(git rev-parse HEAD)`）。
4. GitHub Actions の `release` を main で手動実行し（Run workflow）、build の job が通ることを確認します。あわせて、実行の画面に出る commit と `COMMIT` が同じかも確認。手動実行のときは、署名も公開もしません。
5. 控えた commit にタグを付けて push します（`git tag vX.Y.Z "$COMMIT" && git push origin vX.Y.Z`）。release の job が終わるまで、リポジトリの公開範囲は変えないでください。
6. build・sign・release の3つの job が通ると、下書き（draft）の Release ができます。署名済みのファイルそのものをダウンロードします。

   ```sh
   d=$(mktemp -d) && gh release download vX.Y.Z --repo kozyszoo/damedashi --dir "$d" && ls "$d" | wc -l   # 8
   ```

   先に `$d` の中で上の「確かめ方」を実行します。`verified` と出たときだけ、リポジトリのフォルダに戻って次のコマンドを実行します。ファイルを展開して中身を調べ、問題がなければ公開します。

   ```sh
   DAMEDASHI_DENYLIST=~/.config/damedashi-oss/denylist.txt PYTHON=.venv/bin/python scripts/scan_release.sh "$d"
   ```

## 署名についての注意

- 署名すると、リポジトリ名、workflow のパス、commit が公開の透明性ログ（Rekor）に記録され、あとから消せません。このため、リポジトリが非公開のあいだは sign の job が動かない条件にしてあります。署名の直前にも GitHub の API で公開状態を確かめ、非公開なら止めます。
- ローカル環境では署名しないでください。ブラウザでログインして署名すると、そのアカウントのメールアドレスが証明書に入り、公開のログに残ります。
- 署名は CI の中で、GitHub が発行する有効期限の短い認証情報（OIDC トークン）を使って行います。長期的な鍵は持ちません。
- 署名用ツールは `.github/requirements/sign.txt` に hash 付きで固定し、sign の job だけでインストールします。
