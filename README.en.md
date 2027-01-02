# damedashi

[日本語](README.md)

damedashi is a CLI tool that works with your web browser. Mark up screenshots of slides, documents, web pages and apps, and it turns the marks into review notes that an AI coding agent can act on. The name comes from *dame-dashi*, Japanese for pointing out what needs fixing.

![A user draws a box around a button, adds a comment and gives the notes to an AI agent. The agent fixes the page. A slide is marked up the same way (screens in Japanese)](docs/assets/demo.gif)

![The annotation screen: page thumbnails on the left, a web page marked up with a box, an arrow and text in the middle, and the list of notes on the right](docs/assets/screen.png)

A note placed on the image includes its coordinates and, when available, the element underneath: a CSS selector for a web page, shapes and text for a PowerPoint slide, or a UI element for an Android app. The agent can use this to find what to change.

> [!NOTE]
> The annotation screen, the generated `SKILL.md` and some CLI messages are currently in Japanese only. Set `DAMEDASHI_LANG=en` to get `review.md`, the request list and server messages in English.

## Features

- Capture Office documents (including PowerPoint), PDF, Markdown, images, web pages, macOS windows, Android and iOS Simulator
- Review a video by preparing a PDF or images that show its scenes next to the script
- Annotate in the browser with boxes, arrows and text
- Export notes as Markdown and JSON
- Check in the next round whether earlier issues were fixed
- Build up rules for your agent (`SKILL.md`) from past feedback

## Quick start

Paste this prompt into your AI agent to have it install damedashi and run a test capture. To install it yourself, go to [Installation](#installation).

```text
Follow the "Installation" section of https://github.com/kozyszoo/damedashi/blob/main/README.en.md
to install damedashi and add its skill to this project.
Ask me first if you need to install tools not covered there, change PATH or overwrite a file.
Finally, capture https://example.com and give me the URL of the annotation screen.
```

Once it is set up, say something like "I want to mark up index.html", and the agent will reply with the URL of the annotation screen. If the agent does not recognize the new skill, restart it.

## Requirements

- macOS, Linux or Windows
- Python 3.11 or later
- Git

Some sources need additional tools. After installation, run `damedashi doctor` to check them.

| Source | Required tools |
|---|---|
| PDF, Markdown | [Poppler](https://poppler.freedesktop.org/) |
| Office documents, including PowerPoint | [LibreOffice](https://www.libreoffice.org/) and Poppler |
| macOS windows | `pyobjc-framework-Quartz` (with uv, add `--with pyobjc-framework-Quartz` to the `uv tool install` command below) |
| Android | `adb` |
| iOS Simulator | Xcode |

## Installation

### 1. Install damedashi

With [uv](https://docs.astral.sh/uv/getting-started/installation/), run these two commands. The second one installs the browser used to capture web pages and Markdown.

```sh
uv tool install --python 3.13 --with-executables-from playwright "damedashi[web,markdown] @ git+https://github.com/kozyszoo/damedashi"
playwright install chromium
```

If `playwright` or `damedashi` is not found after installation, run `uv tool update-shell` and open a new terminal.

<details>
<summary>Without uv, or on Windows</summary>

**macOS and Linux**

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

**Windows**

Use PowerShell. First, run `py -3 --version` and check that Python is 3.11 or later.

```powershell
py -3 -m venv "$HOME\.venv-damedashi"
$env:Path = "$HOME\.venv-damedashi\Scripts;$env:Path"
pip install "damedashi[web,markdown] @ git+https://github.com/kozyszoo/damedashi.git"
playwright install chromium
```

The second line makes `damedashi` available. Run that line again each time you open PowerShell.

</details>

### 2. Add the agent skill

With the [skill](skills/damedashi/SKILL.md), your agent asks for a review, makes the requested changes and records the result. Add it with [APM](https://github.com/microsoft/apm), using the command for your agent.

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

With Codex and Antigravity, we have confirmed the full loop on a web page: receiving the notes, fixing the page and checking it again.

### Untested

- Installing with uv on Linux and Windows
- Adding the agent skill and capturing Android screens on Windows
- Reviewing with GitHub Copilot (we have confirmed only that the skill is added)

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
damedashi learn template <round_dir> --output res.json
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
| `DAMEDASHI_HOME` | Data directory. Default: `$XDG_DATA_HOME/damedashi`, or `~/.local/share/damedashi` (`%LOCALAPPDATA%\damedashi` on Windows) if `XDG_DATA_HOME` is not set |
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
