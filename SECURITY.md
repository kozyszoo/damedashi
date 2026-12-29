# セキュリティ（Security）

## 報告のしかた

脆弱性は、公開の Issue に書かず、GitHub の **Private vulnerability reporting**（このリポジトリの Security タブ →「Report a vulnerability」）で知らせてください。
1週間以内に受け取りの返事をし、直す見込みをお伝えします。直した版を出すまで、内容は公開しないでください。

Please do not open a public issue for a vulnerability. Use GitHub's **Private vulnerability reporting** (Security tab → "Report a vulnerability"). You will get a reply within a week.

## 対象

- 対象: 最新の版の `damedashi` パッケージ（サーバー、撮影、学習）
- 対象外: [既知の制限](docs/security.md#既知の制限) と、脅威モデルの[守らないもの](docs/threat-model.md#守らないものv01)に書いたもの、利用者が自分で用意するリバースプロキシの設定

## 配布物の署名

GitHub の Releases に置くファイルには Sigstore の署名と SBOM を付けます。署名の確かめ方は [docs/release.md](docs/release.md) にあります。署名が一致しないファイルを見つけた場合も、上の窓口から連絡してください。

## 対応する版

v0.x のあいだは、最新の版だけを直します。
