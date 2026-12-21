# jellyfin-newsletter

Automatic Jellyfin newsletter featuring new movies and TV series episodes – as a Docker container, sent via SMTP.

## Features

- Finds movies and episodes added during the last `DAYS` days.
- Groups new episodes by series and season.
- Remembers sent movies and individual episodes to prevent duplicate entries.
- Embeds an optional PNG banner from `splashscreen.png`.
- Sends an HTML email with posters and a plain-text alternative.
- Supports weekly scheduling, single runs, and HTML previews.

## Requirements

- Docker with the Compose plugin
- A Jellyfin server and API key
- An SMTP account or relay

## Setup

1. Copy `.env.example` to `.env`.
2. Replace the example values. `JELLYFIN_URL` must be reachable from the container.
3. Start the service:

   ```sh
   docker compose up -d --build
   ```

The container sends on the configured weekday and hour. Logs are available with `docker compose logs -f`.

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `JELLYFIN_URL` | required | Jellyfin base URL reachable from the container. |
| `JELLYFIN_API_KEY` | required | Jellyfin API key. |
| `JELLYFIN_PUBLIC_URL` | empty | Public Jellyfin base URL for detail links. |
| `DAYS` | `7` | Number of days to look back. |
| `MAX_ITEMS` | `40` | Maximum number of newsletter entries. |
| `MAIL_SUBJECT` | `Neu auf Jellyfin` | Email subject prefix. |
| `SMTP_HOST` | required | SMTP server hostname. |
| `SMTP_PORT` | `587` | SMTP server port. |
| `SMTP_SECURITY` | `starttls` | `starttls`, `ssl`, or `none` (unencrypted). |
| `SMTP_USER` | empty | Optional SMTP username. |
| `SMTP_PASS` | empty | Optional SMTP password. |
| `MAIL_FROM` | required | Sender address, optionally with a display name. |
| `MAIL_TO` | required | Comma-separated recipients; sent as BCC. |
| `SEND_WEEKDAY` | `5` | `0` = Monday through `6` = Sunday. |
| `SEND_HOUR` | `13` | Sending hour in the container's local time. |
| `TZ` | `Europe/Berlin` | Container timezone. |
| `RUN_ONCE` | `false` | Set to `true` to run once and exit. |
| `PREVIEW_PATH` | empty | Write an HTML preview to this path instead of sending email. |
| `HISTORY_PATH` | `newsletter-history.json` | Persistent history file; Compose uses `/data/newsletter-history.json`. |

## Send history

Sent movie and episode IDs are stored in `HISTORY_PATH`. With Docker Compose, the file is `./data/newsletter-history.json` on the host. Keep the `./data` directory to avoid duplicates. Previews do not change the history. The first run after enabling history can still include items sent before history was enabled.

## Banner

A 640×120 placeholder is included as `splashscreen.png`. Replace it in the repository root with your own PNG banner. The banner is embedded at the top of the HTML newsletter and in previews. If the file is missing, the newsletter is sent without a banner. After replacing the file, rebuild and recreate the container:

```sh
docker compose up -d --build --force-recreate
```

## Preview and single runs

Set `RUN_ONCE=true` in `.env` for a single run. To inspect the newsletter without sending it, also set:

```dotenv
PREVIEW_PATH=/out/preview.html
```

The preview is written to `./out/preview.html` on the host. Restart the container after changing `.env`:

```sh
docker compose up -d --build
```

## Security

- Keep `.env` private; it is excluded from Git.
- Use a newly generated Jellyfin API key and SMTP password.
- Prefer `starttls` or `ssl`; `none` transmits credentials and email unencrypted.
- The Jellyfin API key is sent in HTTP headers, not in URL query parameters.

## License

MIT; see [LICENSE](LICENSE).
