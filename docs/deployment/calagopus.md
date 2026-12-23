# Bot on Calagopus

The PTDL_v2 egg is [egg/egg-hungernetbot.json](../../egg/egg-hungernetbot.json). It installs this repository, creates a runtime virtual environment with `uv`, and starts the Discord bot with both webhook routes on one listener. The installer follows the Platform egg convention: it preserves existing `/home/container` files and places the checkout at `/home/container/Bot` when needed. Startup also accepts root and nested Git checkouts.

## Package Compatibility

The bot requires HungerCore `>=1.0.dev9` and MapRes `>=3.0b11`. Older MapRes versions fail on ordinary text that contains colons, such as `12:34:56`. These compatible releases are available on PyPI and are pinned by [uv.lock](../../uv.lock).

When changing package constraints, regenerate the Bot lockfile with `uv lock` and validate it with `uv sync --frozen --no-dev` before updating the egg. Every push runs the tests with the locked packages first, and nothing is released if a test fails or `uv.lock` is out of date.

## Setup

1. Import the egg and create a server using Python 3.12 or 3.13.
2. Allocate one TCP port to the server. Calagopus exposes it as `SERVER_PORT`; both webhook paths share this port.
3. Configure runtime `data/config.yaml` and `data/server.yaml`. Put the Discord token, optional CalagoAPI credentials, bot container ID, webhook secrets, and development guild IDs in `config.yaml`. In `server.yaml`, set `calagoapi-enabled: true` and `server-id` for panel-managed servers; set it to `false` and provide HungerBridge credentials for HungerBridgePy-only servers. Keep both runtime files private. See the [configuration reference](../../README.md#configuration) for full examples.
4. Configure public TLS/reverse-proxy routes to the allocated container port:
   - GitHub: `POST /github/webhook`.
   - HungerBridge: `POST /webhook`, including the `X-Webhook-Token` header.
5. In GitHub, configure the organization or repository webhook with the public GitHub URL and the `webhook-secrets.github` value. Select the event categories the bot supports.
6. Start the server. After startup, `/github link` and `/github route` configure Discord destinations.

GitHub and HungerBridge use separate URL paths on the same HTTP listener and port.

## Persistent Files

The SQLite database and user post definitions live under `/home/container/data` by default:

- `/home/container/data/hungernetbot.sqlite3`
- `/home/container/data/posts/`

The installer copies the bundled sample posts into `data/posts` only when that directory is empty. Keep custom `.md` and `.yaml` posts there; the directory is excluded from Git updates and survives reinstalls.

## Updates

`AUTO_UPDATE=1` pulls the configured Git branch on startup, then runs `uv sync --frozen --no-dev` and starts the `hungernetbot` console command. Set it to `0` to keep the current checkout. Reinstall the server after changing the egg installer itself; re-import and apply egg changes after changing startup commands or variables.

The bot uses a new SQLite database and does not migrate or read the removed legacy database.
