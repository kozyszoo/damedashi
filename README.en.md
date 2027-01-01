# damedashi

[日本語](README.md)

damedashi is a CLI tool that works with your web browser. Mark up screenshots of slides, documents, web pages and apps, and it turns the marks into review notes that an AI coding agent can act on. The name comes from *dame-dashi*, Japanese for pointing out what needs fixing.

![Drawing a box around a button on a web page, adding a comment, and checking the page again after an AI agent has fixed it (screens in Japanese)](docs/assets/demo.gif)

A note placed on the image includes its coordinates and, when available, the element underneath: a CSS selector for a web page, shapes and text for a PowerPoint slide, or a UI element for an Android app. The agent can use this to find what to change.

> [!NOTE]
> The annotation screen, the generated `SKILL.md` and some CLI messages are currently in Japanese only. Set `DAMEDASHI_LANG=en` to get `review.md`, the request list and server messages in English.

## Features

- Capture Office documents (including PowerPoint), PDF, Markdown, images, web pages, macOS windows, Android and iOS Simulator
- Annotate in the browser with boxes, arrows and text
- Export notes as Markdown and JSON
- Check in the next round whether earlier issues were fixed
- Build up rules for your agent (`SKILL.md`) from past feedback

## Quick start

Paste this prompt into your AI agent to have it install damedashi and run a test capture. To install it yourself, go to [Installation](#installation).

```text
Install damedashi so that I can use it in this project.
Follow the "Installation" section of https://github.com/kozyszoo/damedashi/blob/main/README.en.md.

1. Check that this is macOS or Linux and that Python 3.11 or later, Git and APM (https://github.com/microsoft/apm) are available. If anything is missing, ask me before you install it.
2. Install damedashi in a virtual environment, then install Chromium with Playwright.
3. So that the damedashi command also works outside the virtual environment, put a symbolic link to it in a user directory on PATH, such as ~/.local/bin. Ask me first if this would overwrite a file or change my PATH settings.
4. From the root of this project, add the skill with the APM command for the agent I am using now.
5. Run damedashi doctor, then tell me what can be captured and which tools are missing.
6. To confirm that it works, capture https://example.com with damedashi request and give me the URL of the annotation screen.
```

Once it is set up, ask for something like "I want to mark up index.html", and the agent will reply with the URL of the annotation screen. If the agent does not recognize the new skill, restart it.

## Requirements

- macOS or Linux
- Python 3.11 or later
- Git

Some sources need additional tools. After installation, run `damedashi doctor` to check them.

| Source | Required tools |
|---|---|
| PDF, Markdown | [Poppler](https://poppler.freedesktop.org/) |
| Office documents, including PowerPoint | [LibreOffice](https://www.libreoffice.org/) and Poppler |
| macOS windows | `pyobjc-framework-Quartz` |
| Android | `adb` |
| iOS Simulator | Xcode |

## Installation

### 1. Install damedashi

First, check that `python3` is version 3.11 or later.

```sh
python3 --version
```

If it is older (the Python that ships with macOS may be 3.9), install Python 3.11 or later and replace `python3` in the first line below with the versioned name, such as `python3.13`.

```sh
python3 -m venv ~/.venv-damedashi
source ~/.venv-damedashi/bin/activate
pip install "damedashi[web,markdown] @ git+https://github.com/kozyszoo/damedashi.git"
playwright install chromium
```

### 2. Add the agent skill

With the [skill](skills/damedashi/SKILL.md), your agent asks for a review, fixes the notes and records the result. Add it with [APM](https://github.com/microsoft/apm), using the command for your agent.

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

With Codex and Antigravity, we have confirmed the full loop on a web page: receiving the notes, fixing the page and checking it again. With GitHub Copilot, we have only confirmed that the command adds the skill; reviewing with it is untested.

## Usage

### 1. Start a review

```sh
damedashi request slides.pptx
```

This captures the file and prints a URL for the annotation screen. Open it in a browser, add your notes and submit them.

> [!WARNING]
> The URL contains a sign-in code. Do not share it or paste it into logs or chats.

To capture a local development server, add `--allow-local`:

```sh
damedashi request http://localhost:3000 --allow-local
```

### 2. Receive the notes

Pass the `id` printed by `request`:

```sh
damedashi receive <id> --wait
```

Once the review is submitted, this prints the path to `review.md`. Give that file to your agent.

```markdown
## #1（page 1・box・must）
- Comment: The button is too pale to look clickable
- Position (px): (42, 253) → (268, 359)
- Element: id=button.reserve-button name=button (index.html [desktop]) Reserve a table
```

The example is abridged. The actual `review.md` also contains the path of the source file and the text found in the marked area. The same folder contains `review.json` ([schema](docs/review-schema.md), in Japanese) and images with the notes drawn on them.

Reopening a note from the previous round keeps its original coordinates. If the image size has changed, redraw it.

When you capture a file, the output goes to `reviews/` next to it. If the file is in a shared or synced folder, pass `--out <dir>` to `request` to save the output elsewhere.

### 3. Record what was done

Create a template from the `round_dir` printed by `receive`:

```sh
damedashi learn template <round_dir> > res.json
```

For each note, describe the fix in `done`. Then set `rule` if it should apply from now on, or give the reason in `oneoff` if it applies only this time. Notes marked 今後も守る ("always apply") in the annotation screen require a `rule`.

```json
{
  "items": [
    {
      "id": 1,
      "action": "fixed",
      "done": "Darkened the button background",
      "rule": { "new": "Keep enough contrast between buttons and the background" }
    }
  ],
  "overall_rules": []
}
```

To refer to an existing rule, use its ID, as in `"rule": "R001"`. Then record the result:

```sh
damedashi learn record <round_dir> res.json
```

Rules are written to a separate `SKILL.md` for slides, documents and screens. A rule is listed as confirmed (確定) once it has been applied in two or more reviews or marked to always apply, and as a candidate (候補) until then.

To finish without recording rules, run `damedashi done <id>` instead. See `damedashi --help` for other commands.

## Configuration

| Environment variable | Description |
|---|---|
| `DAMEDASHI_LANG` | Output language: `ja` (default) or `en` |
| `DAMEDASHI_PORT` | Server port. Default: `4331` |
| `DAMEDASHI_HOME` | Data directory. Default: `$XDG_DATA_HOME/damedashi`, or `~/.local/share/damedashi` if `XDG_DATA_HOME` is not set |
| `DAMEDASHI_RULES_DIR` | Where rules (`SKILL.md`) are written. Default: `rules/` in `DAMEDASHI_HOME` |
| `DAMEDASHI_PUBLIC_URL` | Public URL when using damedashi from another device through a reverse proxy |

## Security

The server listens on `127.0.0.1` only. Access to private addresses is blocked by default when capturing web pages.

See the [security notes](docs/security.en.md) for how sign-in works and the known limitations, and the [threat model](docs/threat-model.md) (in Japanese) for what is in scope. If you install a wheel from [Releases](https://github.com/kozyszoo/damedashi/releases), see [how to verify its signature](docs/release.md#確かめ方) (in Japanese). To report a vulnerability, follow [SECURITY.md](SECURITY.md).

## Customizing for shared reviews

The published version runs on your own computer and is designed for self-review only. If you customize it to support multiple users, you can review together on the web or ask clients to review your work. Sign-in in the published version is designed for one person, so do not share the URL of the annotation screen with anyone else.

## Contributing

Issues and pull requests are welcome in English or Japanese. See [CONTRIBUTING.md](CONTRIBUTING.md) (in Japanese) for the development setup.

## License

[Apache License 2.0](LICENSE)
