# jellyfin-newsletter

## Description
Automatic Jellyfin newsletter featuring new films and TV series episodes – as a Docker container, sent via SMTP.
## Setup

1. Copy `.env.example` to `.env`.
2. Set the Jellyfin URL and API key, SMTP settings, sender, and recipients in `.env`.
3. Start the service with `docker compose up -d --build`.

Keep `.env` private; it is excluded from Git. Use a newly generated Jellyfin API key and SMTP password rather than credentials that may have been exposed.
