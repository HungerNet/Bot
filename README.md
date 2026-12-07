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
| `BRIDGE_WEBHOOK_TOKEN` | Yes | Shared token for HungerCore's webhook receiver. |
| `GITHUB_WEBHOOK_SECRET` | Yes | GitHub webhook signing secret. |
| `WEBHOOK_HOST` | No | Bind address for the shared webhook listener; defaults to `0.0.0.0`. |
| `WEBHOOK_PORT` | No | Shared GitHub/HungerBridge webhook port; defaults to Calagopus's `SERVER_PORT`, or `8000` outside Calagopus. |
| `DATABASE_PATH` | No | New SQLite database path; defaults to `./data/hungernetbot.sqlite3`. |
| `POSTS_DIRECTORY` | No | Named post directory; defaults to `./posts`. |
| `DEV_GUILD_IDS` | No | Comma-separated guild IDs for immediate slash command sync. |

Set these variables in the process environment or your deployment platform. On first startup, MapRes `loadConfig` creates `data/config.yaml` from `defaultconfigs/config.yaml`. It does not overwrite an existing file. Edit that file and restart the bot.

Set `bot-server-id` in `data/config.yaml` to the Calagopus server ID that runs this bot. When it is `CHANGE_ME`, `/restart` remains disabled. The command is limited to Discord Administrators, asks for confirmation, and restarts the bot container for every guild it serves.

On first startup, the bot also creates `data/permissions.yaml` with empty `users` and `roles` mappings. Add Discord user or role IDs with lists of permission nodes, then restart the bot:

```yaml
users:
  "123456789012345678":
    - ping
roles:
  "234567890123456789":
    - smp.admin
  "345678901234567890":
    - "*"
  "456789012345678901":
    - github.*
```

Command nodes use the slash-command path directly; dots separate nested commands. A node grants its descendants, so `smp.admin` grants both `/smp admin run` and `/smp admin statistics`. `*` matches every command, `github.*` matches every GitHub command, and `smp.*` matches every SMP command. User IDs and role IDs are alternative grants. Server owners and members with Discord Administrator bypass this file; Manage Server alone does not. Everyone else is denied unless a user or one of their roles matches.

```yaml
servers:
  - bot-id: smp
    oxide-id: smp
    description: Survival Multiplayer Server
    display-name: SMP
    calagopus:
      server-id: 75e88326-0ace-4866-af62-845493ccdced
    hungerbridge:
      url: https://smp.example.com
      token-id: root
      token-secret: replace-with-hungerbridge-secret
```

The `name` is the Discord command root and must be lowercase, unique, 1-32 characters, and valid Discord command syntax. The `description` is shown in Discord, `display-name` is used in embeds, and `address` is optional. Bot startup fails if the generated `data/config.yaml` is invalid.

For Calagopus, allocate one `SERVER_PORT`. Both webhook routes share it: `/github/webhook` for GitHub and `/webhook` for HungerBridge.

## Commands

- `/settings show`, `/settings notification-channel`, `/settings owner`, and `/settings clear` configure per-server values. Use `/bot-id oxide channel` or `/bot-id oxide clear` to configure Oxide notifications for a specific server. Access is controlled by `data/permissions.yaml`.
- Settings are independent per Discord server. Without a notification channel, the bot skips its ready notification. Oxide channels are configured separately for each server, and the alert owner is only mentioned in critical alerts.
- Each configured YAML server name becomes a top-level command group, such as `/smp status`, `/smp players`, and `/smp power`.
- `/smp admin run` and `/smp admin statistics` are controlled by their `smp.admin` permission node.
- `/github link`, `/github unlink`, `/github list`, and `/github route` manage repository destinations and use their respective `github.*` wildcard or exact nodes.
- `/post <name>` publishes a configured `.md` or `.yaml` file to the channel where it is invoked and uses the `post` node.
- `/permissions check` lets the server owner or a Discord Administrator check whether a member can use a command. Enter paths such as `/smp players` or `smp.players`.
- `/ping` and `/help` provide bot status and command guidance.
- Commands that were previously ephemeral accept `ephemeral: false` to make their response public. The default remains `ephemeral: true`.

The shared webhook server handles GitHub at `/github/webhook` and HungerBridge at `/webhook`. Configure the GitHub URL and `GITHUB_WEBHOOK_SECRET` in each organization or repository webhook; HungerBridge requests use the `X-Webhook-Token` header.

## Post Files

The configured posts directory is created on startup. `/post update` resolves `update.md` or `update.yaml`; specify an extension when both exist. Every invocation posts again. The bot does not keep a posting history or suppress duplicates.

Use `.md` for regular Discord Markdown message content. Use `.yaml` for structured messages with content, embeds, polls, attachments, supported message flags, and URL buttons. YAML is declarative; it cannot run code or define custom button callbacks. Mentions use Discord mention syntax or IDs, not bare usernames.

```yaml
content: 'A new community update is available.'
allowed_mentions:
  everyone: false
  users: true
  roles: false
  replied_user: false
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
```

Attachments are relative to the posts directory. Embed colors accept an integer or hex string. Polls accept a question, 2–10 answers, a duration from 1–32 hours, and an optional `multiple` boolean. `tts`, `silent`, and `suppress_embeds` control supported Discord message flags. `allowed_mentions` supports independent `everyone` (including `@here`), `users`, `roles`, and `replied_user` booleans. Any omitted value retains Discord's default behavior; omit the whole mapping to leave mention handling unchanged.

## Development

```bash
python -m pip install -e '.[dev]'
pytest
```

The bot starts with a fresh SQLite database; it does not import data from previous versions.
