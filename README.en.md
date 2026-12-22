# damedashi

Draw boxes, arrows and notes on slides, PDFs, web pages and app screens, and hand the feedback to your AI coding agent with its location attached.
Each note carries what is under it: the text and shapes of a slide, the CSS selector of a web element, or the Android view.

![Drawing a box around a button on a web page and adding a comment: review.md records the element's CSS selector, an AI agent fixes the page, and the next round checks the fix (screens in Japanese)](docs/assets/demo.gif)

The name is Japanese: *dame-dashi* means "pointing out what is wrong". The tool is made for Japanese users first. Set `DAMEDASHI_LANG=en` for English output (review.md, the request list and server messages). The annotation screen and CLI messages are Japanese only in v0.1.

Status: v0.1, the first release. It is not on PyPI yet; install it from [GitHub Releases](https://github.com/kozyszoo/damedashi/releases).

## What it does

- Capture: pptx, PDF, Office documents, Markdown, images, web pages (including your local dev server), Mac windows, Android, iOS Simulator
- Annotate: in the browser, with boxes, arrows, text and whole-page notes. Works on a phone
- Hand over: `out/review.md` (the list your agent reads), `out/review.json` ([schema](docs/review-schema.md)), and images with the marks drawn plus a crop for each note placed on the image
- Learn: record how each note was handled, and repeated feedback becomes fix rules (a SKILL.md your agent can read)

## Install

Download `damedashi-0.1.0-py3-none-any.whl` and the other files for the same release from Releases. Verify the signatures as described in [docs/release.md](docs/release.md) before installing.

```sh
python3 -m venv ~/.venv-damedashi
~/.venv-damedashi/bin/pip install "./damedashi-0.1.0-py3-none-any.whl[web,markdown]"
~/.venv-damedashi/bin/playwright install chromium     # the browser used to capture web pages and Markdown
export PATH="$HOME/.venv-damedashi/bin:$PATH"
```

## Usage

```sh
damedashi doctor                     # check what capturing needs (LibreOffice for Office files, Poppler for PDF)
damedashi request slides.pptx        # capture, and print a sign-in link to the annotation screen (one use, 10 minutes)
damedashi receive <id> --wait        # when submitted, print where out/review.md is
damedashi learn template <round dir> > res.json
# for each note, fill in done (what you did) and either rule or oneoff, then record
#   a new rule: "rule": {"new": "Left-align headings"}   an existing rule: "rule": "R001"
#   a one-off: "oneoff": "why it applies only here" (not allowed for notes marked to keep in future)
damedashi learn record <round dir> res.json
```

When you capture a file, the images and notes go to `reviews/` next to it. If the file is in a shared or synced folder, choose another place with `--out <dir>`.

## Security

- The server listens on 127.0.0.1 only. To use it from another device, put your own reverse proxy in front and set `DAMEDASHI_PUBLIC_URL`.
- The link carries a sign-in code: a secret that works once, for 10 minutes. Opening it sets an HttpOnly cookie and removes the code from the URL. Whoever opens it first gets a 30-day session that can see all your requests, so do not pass the link on or paste it into logs or chats. `damedashi logout --all` deletes every session and unused code.
- When capturing web pages, loads to private addresses (intranet, loopback, cloud metadata) are stopped before connecting. To capture your own dev server (e.g. `http://localhost:3000`), add `--allow-local`: only the host and port of the URL you passed are allowed, and cloud metadata addresses never are. Redirects are followed hop by hop and checked before connecting.
- The annotation screen sends only coordinates and text. Images are drawn on the server from the original captures.

### Known limits

- Name resolution is not pinned to the address the browser connects to, so DNS rebinding is not fully prevented.
- After damedashi checks a redirect chain, the browser follows it again. If the server answers differently the second time, that is noticed only after connecting, and the capture is discarded.
- The sign-in cookie is not separated by port, so other services on the same 127.0.0.1 may receive it.
- A local HTML page can read the web assets (html, css, js, images, fonts, video) in its own folder. Hidden files and other file types (.md, .json, .env ...) are not served. Keep files you do not want exposed out of that folder.
- When a note from the previous round is reopened, it keeps the previous image's coordinates. If the image size changed, redraw it.

macOS and Linux (no Windows). Python 3.11 or later.

Release files on GitHub Releases come with Sigstore signatures and a CycloneDX SBOM. How to verify them: [docs/release.md](docs/release.md) (in Japanese; the commands are the same).

Report vulnerabilities as described in [SECURITY.md](SECURITY.md). What is and is not protected: [docs/threat-model.md](docs/threat-model.md). How to help: [CONTRIBUTING.md](CONTRIBUTING.md).

License: Apache-2.0
