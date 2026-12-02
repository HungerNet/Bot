# HungerNet Bot
HungerNet's official Discord bot.

## Installation

```bash
python -m pip install hungernetbot
```

Run the bot with `hungernetbot` or `python -m hungernetbot` after configuring the environment.

For container deployment, see the [Calagopus egg guide](docs/deployment/calagopus.md).

## Configuration

The bot reads configuration from environment variables. Secrets are never stored in the package.

| Variable | Required | Purpose |
| --- | --- | --- |
| `DISCORD_TOKEN` | Yes | Discord bot token. |
| `PANEL_URL` | Yes | Calagopus panel base URL. |
| `PANEL_API_KEY` | Yes | Calagopus API key. |
| `SERVER_ID` | Yes | Minecraft server UUID or short ID. |
| `SERVER_STAFF_ROLE_ID` | Yes | Role allowed to use server admin commands. |
| `NOTIFICATION_CHANNEL_ID` | Yes | Ready and HungerBridge event notifications. |
| `OWNER_ID` | Yes | Owner account for critical alerts and server access. |
| `BRIDGE_URL` | Yes | HungerBridge endpoint for the Minecraft server. |
| `BRIDGE_TOKEN_ID` | Yes | HungerBridge token ID. |
| `BRIDGE_TOKEN_SECRET` | Yes | HungerBridge token secret. |
| `BRIDGE_WEBHOOK_TOKEN` | Yes | Shared token for HungerCore's webhook receiver. |
| `GITHUB_WEBHOOK_SECRET` | Yes | GitHub webhook signing secret. |
| `SERVER_NAME` | No | Display name; defaults to `Hunger SMP`. |
| `SERVER_DOMAIN` | No | Public server address; defaults to `localhost`. |
| `MINECRAFT_SERVER_PORT` | No | Public Minecraft server port; defaults to `25565`. |
| `WEBHOOK_HOST` | No | Bind address for both webhook servers; defaults to `0.0.0.0`. |
| `BRIDGE_WEBHOOK_PORT` | No | HungerBridge webhook port; defaults to `8081`. |
| `GITHUB_WEBHOOK_PORT` | No | GitHub webhook port; defaults to the container's `SERVER_PORT`, or `8000` outside Calagopus. |
| `DATABASE_PATH` | No | New SQLite database path; defaults to `./data/hungernetbot.sqlite3`. |
| `POSTS_DIRECTORY` | No | Named post directory; defaults to `./posts`. |
| `DEV_GUILD_IDS` | No | Comma-separated guild IDs for immediate slash command sync. |

Set these variables in the process environment or your deployment platform. Rotate credentials that were present in the legacy source before deploying; removing source files does not remove values from Git history.

For Calagopus, allocate the primary `SERVER_PORT` for GitHub webhooks and a second port for the HungerBridge webhook. Set `BRIDGE_WEBHOOK_PORT` to the second allocation. The panel must expose both ports publicly or through your reverse proxy.

## Commands

- `/server status` and `/server players` report server state.
- `/server admin run`, `/server admin power`, and `/server admin statistics` require the configured owner or staff role.
- `/github link`, `/github unlink`, `/github list`, and `/github route` manage repository destinations. These require Manage Server permission.
- `/post <name>` publishes a configured `.md` or `.yaml` file to the channel where it is invoked. This requires Manage Server permission.
- `/ping` and `/help` provide bot status and command guidance.

The GitHub receiver listens at `/github/webhook`. Configure that URL and `GITHUB_WEBHOOK_SECRET` in each GitHub repository's webhook settings. The HungerBridge receiver listens at `/webhook` and checks the `X-Webhook-Token` header.

## Post Files

The configured posts directory is created on startup. `/post update` resolves `update.md` or `update.yaml`; specify an extension when both exist. Every invocation posts again. The bot does not keep a posting history or suppress duplicates.

Use `.md` for regular Discord Markdown message content. Use `.yaml` for structured messages with content, embeds, polls, attachments, mention rules, supported message flags, and URL buttons. YAML is declarative; it cannot run code or define custom button callbacks. User mentions must use Discord mention syntax or IDs, not bare usernames.

```yaml
content: 'A new community update is available.'
embeds:
  - title: 'What changed'
    description: 'Read the [update notes](https://example.com/updates).'
    color: '#C82828'
    fields:
      - name: 'Highlights'
        value: 'New maps and server improvements'
        inline: false
buttons:
  - label: 'Read more'
    url: 'https://example.com/updates'
allowed_mentions:
  everyone: false
  users: true
  roles: true
```

Attachments are relative to the posts directory. Embed colors accept an integer or hex string. Polls accept a question, 2–10 answers, a duration from 1–32 hours, and an optional `multiple` boolean. `tts`, `silent`, and `suppress_embeds` control supported Discord message flags.

## Development

```bash
python -m pip install -e '.[dev]'
pytest
```

The bot starts with a fresh SQLite database; it does not import data from previous versions.
