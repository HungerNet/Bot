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

CalagoAPI can be disabled globally with `calagoapi: false`. Otherwise, set `calagoapi.panel-url` and `calagoapi.panel-api-key`. Each `server.yaml` entry explicitly selects a backend using `calagoapi-enabled`: enabled servers need `server-id`; disabled servers need `minecraft-server` HungerBridge connection details and use HungerBridgePy. The two backends can be mixed in one bot. The bot starts even when the panel is unreachable; it logs a warning for each server it cannot load, and their commands work again once the panel answers.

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

### Feast and Famine (optional)

Feast and Famine (Fabric, Paper, Purpur and Folia) sends a webhook whenever a server's world state changes (Plenty, Balance, Famine I–III, Blight). The bot can post these changes as Discord embeds. The integration is off by default (`feast-and-famine: false`). While it is off, the bot registers no Feast and Famine webhook handlers and no `faf` commands.

To enable it, replace `false` with a mapping in `data/config.yaml`. Every key is optional:

```yaml
feast-and-famine:
  enabled: true
  show-effects: true            # list the state's gameplay effects in the embed
  mention-owner-on: [blight]    # mention the alert owner (/settings owner) for these states
  notify:                       # which events are posted
    state-changes: true
    tier-changes: false         # Balance or Plenty grew older
    warnings: false             # a change is coming; the change follows within minutes
    champions: true             # a Blight's champion is coming, has appeared or was defeated
    surges: true                # a Blight Surge begins or is over
    bounties: false             # a player completed a bounty
  states:                       # per-state embed overrides: title, description, color
    famine_1:
      title: ':triangle_alert_yellow: Famine I'
      description: 'Crops wither. Hunger comes faster.'
      color: '#E6C229'
```

Then link each Minecraft server and pick a channel:

1. In `data/server.yaml`, give the server `faf-id: <id>`. Use the mod's `server-id` in `webhooks.yaml`: lowercase letters, digits, `-` or `_`, unique per bot.
2. In the mod's `FeastAndFamine/webhooks.yaml` (in `config/` on Fabric, `plugins/` on Paper), turn webhooks on with `url: http://<bot host>:<WEBHOOK_PORT>/webhook` and `token:` set to the bot's `webhook-secrets.hungercore`.
3. In each Discord server, run `/<bot-id> faf channel` in the target channel. `/<bot-id> faf clear` stops the posts. `/<bot-id> faf status` shows the state, tier and age the server last reported.

The bot handles these events. An event that the mod sends twice is posted once.

| Event | Posted as |
|---|---|
| `faf_state_changed` | The new and previous state, how long that lasted, the cause and, optionally, the effects |
| `faf_tier_changed` | The state's new tier and the message players saw (off by default) |
| `faf_transition_warning` | A change is coming; it does not say where to, because the mod does not (off by default) |
| `faf_champion_warning`, `faf_champion_appeared` | Which champion comes to the world spawn, and when, in the champion's color |
| `faf_champion_defeated` | Who defeated it, and the weapon it left, if any |
| `faf_surge_started`, `faf_surge_ended` | The message players saw |
| `faf_bounty_completed` | The player and the bounty (off by default) |
| `faf_webhook_test` | Sent by `/faf debug webhook` in game |

Requests with a wrong token get HTTP 401, as with other HungerCore webhooks. Events for a `faf_id` that no server uses are ignored.

### HungerNet (optional)

A Minecraft server that reports to HungerNet can have its leaderboards in Discord, and a role for players who linked their account. Both are off until the server has a HungerNet token in `data/server.yaml`; without one, the bot registers no `top` or `linked-role` commands and never contacts HungerNet.

1. In HungerNet's admin, open **Minecraft**, choose the server, select **Connect the Discord bot**, and copy the token. It is shown once.
2. Add it to that server in `data/server.yaml`, then restart the bot:

   ```yaml
   servers:
     - bot-id: smp
       # ...
       hungernet:
         token: hnmb_replace-with-the-token
         # api-url: https://api.hungernet.dev/api/v1   # the default
   ```

### Leaderboards

`/<bot-id> top` shows the ten best players: by time played this week, unless another `board` (kills, deaths, distance, blocks mined, villager trades) or `period` (this month, all time) is chosen. The names link to the players' pages. Players who hid themselves on HungerNet are left out. Weeks start on Monday and months on the 1st, at midnight UTC, like on the site.

As with every command, only server owners and administrators can use it until `data/permissions.yaml` allows it. To let everyone, give the node to Discord's @everyone role, whose ID is the ID of the Discord server itself:

```yaml
roles:
  "123456789012345678":   # the Discord server's ID
    - smp.top
```

### Linked player role

Players can link their Minecraft account to [HungerNet](https://account.hungernet.dev/minecraft) with `/link` in game. The bot can give those who did a Discord role.

1. In Discord, open **Server Settings → Roles**. Turn on **Manage Roles** for the bot's role, and drag it above the role you want to give.
2. Run `/<bot-id> linked-role set` and choose the role. `/<bot-id> linked-role clear` stops giving it and takes it back.

To get the role, a player types `/link` in game, opens the link while signed in to HungerNet, and connects Discord to the same HungerNet account. The bot checks every 5 minutes, so the role can take that long to appear or go away. It also returns by itself when a linked member rejoins the Discord server.

- The bot only takes the role from members it gave it to. Members who got it by hand keep it.
- Every player can link an account, so the bot refuses roles with staff permissions such as Ban Members, and roles that `data/permissions.yaml` lets use staff commands. It also stops giving a role that gets them later.
- While HungerNet is unreachable or refuses the token, nobody's role changes. The log says so once, and again when it works.
- If more than half of the members with the role (and more than five) are suddenly no longer linked, the bot waits an hour before taking it back, in case that is a mistake.
- Run `/<bot-id> linked-role clear` before you remove the token from `server.yaml`. Otherwise members keep the role.
- The bot does not need the privileged Server Members intent for this.

## Commands

- `/settings show`, `/settings notification-channel`, `/settings owner`, and `/settings clear` configure per-server values. Use `/bot-id oxide channel` or `/bot-id oxide clear` to configure Oxide notifications for a specific server, and `/bot-id faf channel` or `/bot-id faf clear` for Feast and Famine notifications (only when that integration is enabled and the server has a `faf-id`). `/bot-id linked-role set` and `/bot-id linked-role clear` manage the [linked player role](#linked-player-role) (only when the server has a HungerNet token). Access is controlled by `data/permissions.yaml`.
- Settings are independent per Discord server. Without a notification channel, the bot skips its ready notification. Oxide channels are configured separately for each server, and the alert owner is only mentioned in critical alerts.
- Each configured YAML server name becomes a top-level command group, such as `/smp status`, `/smp players`, and `/smp power`. Servers with a HungerNet token also have [`/smp top`](#leaderboards).
- CalagoAPI-backed servers expose `/bot-id power`; HungerBridge-only servers omit panel power controls. Both server types expose bridge-backed `/bot-id players`, `/bot-id admin statistics`, and `/bot-id admin run` when configured as Minecraft servers. On other CalagoAPI-backed servers, `/bot-id admin run` sends the command through the panel, which returns no output.
- `/smp admin run` and `/smp admin statistics` are controlled by their `smp.admin` permission node.
- `/github link`, `/github unlink`, `/github list`, and `/github route` manage repository destinations and use their respective `github.*` wildcard or exact nodes. Routing a category of a repository that is not linked delivers only that category; use `/github link` to receive the rest.
- `/post <name>` publishes a configured `.md` or `.yaml` file to the channel where it is invoked and uses the `post` node.
- `/permissions check` lets the server owner or a Discord Administrator check whether a member can use a command. Enter paths such as `/smp players` or `smp.players`.
- `/ping` and `/help` provide bot status and command guidance.
- Commands that were previously ephemeral accept `ephemeral: false` to make their response public. The default remains `ephemeral: true`. `/bot-id top` is the other way round: public, unless you set `ephemeral: true`.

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

Attachments are relative to the posts directory. Embed colors accept an integer or hex string. Polls accept a question, 2–10 answers, a duration from 1–768 hours (32 days), and an optional `multiple` boolean. `tts`, `silent`, and `suppress_embeds` control supported Discord message flags. `allowed_mentions` supports independent `everyone` (including `@here`), `users`, `roles`, and `replied_user` booleans. Any omitted value retains Discord's default behavior; omit the whole mapping to leave mention handling unchanged.

## Development

```bash
python -m pip install -e '.[dev]'
pytest
```

The bot starts with a fresh SQLite database; it does not import data from previous versions.
