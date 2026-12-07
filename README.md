# HungerNet Bot
HungerNet's official Discord bot.

## Installation

```bash
python -m pip install hungernetbot
```

Run the bot with `hungernetbot` or `python -m hungernetbot` after configuring the runtime YAML files.

For container deployment, see the [Calagopus egg guide](docs/deployment/calagopus.md).

## Configuration

HNB reads secrets and application settings from runtime `data/config.yaml`, and server definitions from runtime `data/server.yaml`. MapRes creates both from packaged defaults on first startup and fills missing values without replacing existing overrides. Keep runtime config files private; do not commit real tokens or API keys.

CalagoAPI can be disabled globally with `calagoapi: false`. Otherwise, set `calagoapi.panel-url` and `calagoapi.panel-api-key`. Each `server.yaml` entry explicitly selects a backend using `calagoapi-enabled`: enabled servers need `server-id`; disabled servers need `minecraft-server` HungerBridge connection details and use HungerBridgePy. The two backends can be mixed in one bot.

Set `bot.bot-token` and both `webhook-secrets` in `config.yaml`. `bot.server-id` is optional and identifies the Calagopus container running HNB; without it, `/restart` is not registered. That command also requires CalagoAPI and Discord Administrator permission, asks for confirmation, and restarts the bot container for every guild it serves.

The egg retains deployment-only settings such as Git branch, auto-update, webhook bind/port allocation, database path, and posts directory. `WEBHOOK_PORT` defaults to the Pterodactyl `SERVER_PORT` allocation or `8000`; `DATABASE_PATH` defaults to `./data/hungernetbot.sqlite3`; `POSTS_DIRECTORY` defaults to `./posts`.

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

Example `data/config.yaml`:

```yaml
calagoapi:
  panel-url: https://panel.example.com
  panel-api-key: replace-with-api-key
bot:
  server-id: replace-with-bot-container-id
  bot-token: replace-with-discord-token
  development-guild-ids: []
webhook-secrets:
  hungercore: replace-with-hungercore-secret
  github: replace-with-github-secret
```

Set `calagoapi: false` to run without Calagopus. Each `data/server.yaml` entry must have a unique lowercase `bot-id` (the Discord command root) and an explicit `calagoapi-enabled` boolean. Enabled servers require `server-id`; disabled servers require `minecraft-server` HungerBridge connection details. `oxide-id` is only used for servers running Oxide on CalagoAPI.

Example `data/server.yaml`:

```yaml
servers:
  - bot-id: lobby
    display-name: Lobby
    description: Generic Calagopus server
    calagoapi-enabled: true
    server-id: replace-with-server-id
    minecraft-server: false

  - bot-id: smp
    oxide-id: smp
    display-name: SMP
    description: Survival server
    calagoapi-enabled: true
    server-id: replace-with-server-id
    minecraft-server:
      server-ip: mc.smp.com
      server-port: 25565
      hungerbridge:
        url: https://api.smp.com
        token-id: replace-with-token-id
        token-secret: replace-with-64-hex-token-secret

  - bot-id: creative
    display-name: Creative
    description: HungerBridge-only server
    calagoapi-enabled: false
    minecraft-server:
      server-ip: mc.creative.com
      server-port: 25565
      hungerbridge:
        url: https://api.creative.com
        token-id: replace-with-token-id
        token-secret: replace-with-64-hex-token-secret
```

For Calagopus, allocate one `SERVER_PORT`. Both webhook routes share it: `/github/webhook` for GitHub and `/webhook` for HungerBridge.

## Commands

- `/settings show`, `/settings notification-channel`, `/settings owner`, and `/settings clear` configure per-server values. Use `/bot-id oxide channel` or `/bot-id oxide clear` to configure Oxide notifications for a specific server. Access is controlled by `data/permissions.yaml`.
- Settings are independent per Discord server. Without a notification channel, the bot skips its ready notification. Oxide channels are configured separately for each server, and the alert owner is only mentioned in critical alerts.
- Each configured YAML server name becomes a top-level command group, such as `/smp status`, `/smp players`, and `/smp power`.
- CalagoAPI-backed servers expose `/bot-id power`; HungerBridge-only servers omit panel power controls. Both server types expose bridge-backed `/bot-id players`, `/bot-id statistics`, and `/bot-id admin run` when configured as Minecraft servers.
- `/smp admin run` and `/smp admin statistics` are controlled by their `smp.admin` permission node.
- `/github link`, `/github unlink`, `/github list`, and `/github route` manage repository destinations and use their respective `github.*` wildcard or exact nodes.
- `/post <name>` publishes a configured `.md` or `.yaml` file to the channel where it is invoked and uses the `post` node.
- `/permissions check` lets the server owner or a Discord Administrator check whether a member can use a command. Enter paths such as `/smp players` or `smp.players`.
- `/ping` and `/help` provide bot status and command guidance.
- Commands that were previously ephemeral accept `ephemeral: false` to make their response public. The default remains `ephemeral: true`.

The shared webhook server handles GitHub at `/github/webhook` and HungerBridge at `/webhook`. Configure GitHub with `webhook-secrets.github`; HungerCore requests use `webhook-secrets.hungercore` in the `X-Webhook-Token` header.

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
