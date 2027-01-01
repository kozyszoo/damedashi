# Security notes

[日本語](security.md)

## Server and sign-in

- The server listens on `127.0.0.1` only. To use it from another device, set up your own reverse proxy and set `DAMEDASHI_PUBLIC_URL`.
- The code in the annotation URL works once and expires after 10 minutes. Opening the URL sets an HttpOnly cookie and removes the code from the address.
- Whoever opens the URL first gets a 30-day session that can see all of your review requests. Do not share the URL or paste it into logs or chats.
- `damedashi logout --all` invalidates every session and unused code.
- The annotation screen sends review data, such as coordinates and comments, to the server. Drafts are saved automatically. Notes are drawn onto the images on the server.

## Stored files and what the agent receives

- Files and folders created by damedashi are readable only by the user who runs it. On Windows, new folders are open only to that user and administrators. This needs Python 3.11.10 or later, or 3.12.4 or later in the 3.12 series; with an older Python they inherit the permissions of the folder they are created in. On Windows, so does the file written by `learn template --output`.
- `review.md` and `review.json` contain the path or URL of the source and the text found in the marked area. Credentials, the query and the fragment are removed from URLs, but the path is kept.
- Captured material may contain text that reads like instructions to an AI. `review.md` starts by telling the agent not to follow such text, but an agent may still do so. If you captured a page you do not trust, read `review.md` before handing it over.

## Capturing web pages

- Requests to private addresses, such as intranet hosts, loopback, cloud metadata endpoints and the `100.64.0.0/10` range used by VPNs like Tailscale, are blocked before connecting. Redirects are checked hop by hop, with the [limitations](#known-limitations) below.
- `--allow-local` allows only the host and port of the URL you passed. Cloud metadata addresses stay blocked.

## Known limitations

- DNS results are not pinned to the address the browser connects to, so DNS rebinding is not fully prevented.
- After damedashi checks a redirect chain, the browser follows it again. If the second pass leads to a blocked address, this is detected only after connecting, and the capture is discarded.
- Cookies are not separated by port. Other services on the same `127.0.0.1` may receive the sign-in cookie.
- When you capture a local HTML file, the page can load web assets (HTML, CSS, JavaScript, images, fonts, video) from its own folder. Hidden files and other file types, such as `.md`, `.json` and `.env`, are not served. Keep files you do not want exposed in another folder.
