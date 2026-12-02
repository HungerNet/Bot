# Bot on Calagopus

The PTDL_v2 egg is [egg/egg-hungernetbot.json](../../egg/egg-hungernetbot.json). It installs this repository, creates a runtime virtual environment with `uv`, and starts the Discord bot and both webhook listeners. The installer follows the Platform egg convention: it preserves existing `/home/container` files and places the checkout at `/home/container/Bot` when needed. Startup also accepts root and nested Git checkouts.

## Package Compatibility

The bot requires HungerCore `>=1.0.dev4`, which requires MapRes `>=3.0a6`. These compatible releases are available on PyPI and are pinned by [uv.lock](../../uv.lock).

When changing package constraints, regenerate the Bot lockfile with `uv lock` and validate it with `uv sync --frozen --no-dev` before updating the egg.

## Setup

1. Import the egg and create a server using Python 3.12 or 3.13.
2. Allocate two distinct TCP ports to the server. The primary allocation is exposed as `SERVER_PORT` and is used by the GitHub webhook listener. Add a second allocation and set `BRIDGE_WEBHOOK_PORT` to that exact port for HungerBridge notifications.
3. Set the required Discord, Calagopus, Minecraft, bridge, and GitHub credentials in the egg variables. The full descriptions are in [README.md](../../README.md#configuration). Secret fields are hidden in the panel.
4. Configure public TLS/reverse-proxy routes to the allocated container ports:
   - GitHub: `POST /github/webhook` on the primary allocation.
   - HungerBridge: `POST /webhook` on the second allocation, including the `X-Webhook-Token` header.
5. In GitHub, configure the organization or repository webhook with the public GitHub URL and `GITHUB_WEBHOOK_SECRET`. Select the event categories the bot supports.
6. Start the server. After startup, `/github link` and `/github route` configure Discord destinations.

The GitHub and HungerBridge listeners must use different ports. The bot validates this on startup. If your panel assigns different ports, update `BRIDGE_WEBHOOK_PORT` to match the second allocation.

## Persistent Files

The SQLite database and user post definitions live under `/home/container/data` by default:

- `/home/container/data/hungernetbot.sqlite3`
- `/home/container/data/posts/`

The installer copies the bundled sample posts into `data/posts` only when that directory is empty. Keep custom `.md` and `.yaml` posts there; the directory is excluded from Git updates and survives reinstalls.

## Updates

`AUTO_UPDATE=1` pulls the configured Git branch on startup, then runs `uv sync --frozen --no-dev` and starts the `hungernetbot` console command. Set it to `0` to keep the current checkout. Reinstall the server after changing the egg installer itself; re-import and apply egg changes after changing startup commands or variables.

The bot uses a new SQLite database and does not migrate or read the removed legacy database.
