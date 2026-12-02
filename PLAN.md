# Bot Rewrite Plan

## Goals
- Rewrite the Discord bot in `src/hungernetbot/` as a packaged Python library, following the conventions in MapRes, HungerCore, and CalagoAPI.
- Use HungerCore and CalagoAPI for their respective bot responsibilities, with no deprecated library imports or dependencies.
- Remove legacy GitHub relay branding while retaining the confirmed event and repository-routing features.
- Use single-quoted strings, practical typing, and no typing/annotation imports.
- Apply emojis consistently where they improve Discord-facing messages and embeds.
- Restructure the bot around clear responsibilities, removing obsolete code and unnecessary files.

## Inventory and Decisions

| Area | Current behavior / files | Planned disposition | Questions |
| --- | --- | --- | --- |
| Discord startup | `src/old/main.py` starts the bot, syncs commands, starts two webhook services, and posts readiness/product messages. | Replace script-level startup with an explicit package entry point and managed async lifecycle. Keep the readiness notification. |
| Server controls | `src/old/commands.py`, `helpers.py`, `servers.py`: status, player count/list, console command, power actions/buttons, statistics. Currently configured for Hunger SMP. | Rebuild as focused commands/services on CalagoAPI `Panel`/`Server`; enable `calagoapi-minecraft` for HungerBridge-specific operations. Keep commands and fix statistics output. |
| HungerBridge event receiver | `src/old/webhook.py`: receives restart, online, validation, sampling, and error events through HungerCore-compatible webhook behavior and posts Discord embeds/owner alerts. | Keep all event types and alert behavior; use HungerCore's `WebhookServer`, with explicit lifecycle and consistent event messages. |
| GitHub webhook relay | Legacy GitHub integration modules: signed webhooks for issues, pull requests, reviews, pushes, releases, and CI; per-guild repo links and per-event channel routes. Slash commands manage links/routes. | Retain repo management/routing, all six event categories, and general status/help commands. Reorganize as an unnamed GitHub integration with no legacy branding in package names, commands, docs, or runtime output. |
| GitHub review reminders | Legacy reminder task, command/settings, and pull request persistence. | Remove completely, including command, scheduler, and reminder-only database state. |
| Database | Legacy SQLite database stores repo links, guild defaults, routes, and reminder state. | Continue using SQLite for new storage, but start with a new, empty database and filename; do not read, migrate, import, or maintain compatibility with the old schema. Delete the old database with the legacy source as requested. |
| Configuration and credentials | `src/old/utils.py`, `servers.py`, `webhook.py`, and `main.py` contain inline IDs and credential-like values; the standalone GitHub config expects environment settings. | Move secrets and deployment-specific values to environment-based configuration; keep safe defaults only. Remove credential literals from source/history-facing files. | Rotate the credentials that were embedded in the old source before deploying the rewrite. |
| Embeds, emojis, and mentions | `emojis.py`, `mentions.py`, `utils.py`, `send_embed.py`; MapRes global maps are used by both bot and GitHub embeds. | Centralize shared embed branding and emoji/map setup; standardize status/action/event emoji usage. Replace fixed announcement content with a generic named-post command. |
| Generic post tool | `src/old/send_embed.py` builds seven fixed project embeds, which startup posts every time. | Configure a posts directory (default `./posts`, overridable by environment). `/post <name>` resolves `<name>.md` for simple message content or `<name>.yaml` for structured Discord message definitions, then sends directly to the channel where the command was invoked. Extensions are accepted; require one only if both files exist. Every invocation posts again; do not track state, suppress duplicates, or maintain history. |
| Legacy helpers and source | `helpers.py` mixes permission, response, and blocking-call helpers; `src/old/` contains the complete legacy implementation; `src/hungernetbot/` is empty. | Replace with cohesive modules, then remove `src/old/` and the old SQLite file. No transitional legacy imports in the installed package. |
| Packaging and docs | `pyproject.toml` has setuptools discovery and the three library dependencies, but omits runtime dependencies used by old source; README only documents `pip install`. No Bot tests are present. | Match the reference packages' `src/` layout and metadata; declare Discord, SQLite, web server, and Minecraft extension runtime dependencies; document environment configuration, project Markdown conventions, and command usage; add focused tests. |

## Proposed Package Shape
- `hungernetbot/`: public package exports and bot construction.
- `config.py`: environment-backed settings and validation.
- `bot.py`: Discord client, command registration, startup/shutdown.
- `commands/`: server controls, GitHub management, and general commands, separated by responsibility.
- `github/`: webhook validation, event routing/embeds, and persistence for retained GitHub features.
- `webhooks.py`: HungerBridge webhook event handlers and service lifecycle.
- `embeds.py` and `emojis.py`: shared presentation helpers and consistent emoji mapping.
- `__main__.py`: optional `python -m hungernetbot` entry point.
- `tests/`: focused tests for webhook validation/routing, fresh database behavior, Markdown/YAML parsing, and command-facing behavior.

This is a starting shape. The feature scope below is confirmed; only the project publishing interaction details remain open.

## Work Sequence
1. Finalize the post-file schema and the `hungernetbot` module structure.
2. Implement the rewrite using HungerCore and CalagoAPI, including the optional Minecraft extension.
3. Remove obsolete `src/old/` code and all legacy product naming; the new database starts empty and has no import path from the old database.
4. Run focused tests and packaging/import checks; update documentation and examples as needed.

## Verification
- No imports, dependencies, source files, docs, commands, or runtime output refer to the deprecated library.
- No legacy GitHub integration product naming remains; agreed GitHub behavior is preserved.
- The package builds/imports with its declared dependencies and documented entry points.
- Relevant tests and static checks pass.

## Confirmed Decisions
- This is a clean rewrite: no backwards compatibility, migration, or old data import. Use SQLite for the new bot and delete the old database with the legacy source.
- Remove stale PR reminders completely.
- Retain repo management/routing, issues, pull requests, reviews, pushes, releases, CI, and general GitHub status/help commands.
- Retain Minecraft server commands, all HungerBridge event notifications, and the ready notification.
- Declare `calagoapi-minecraft` as a runtime dependency.
- Replace fixed startup announcements with a configurable posts directory and `/post <name>`. Resolve `.md` for plain message content or `.yaml` for structured Discord message definitions. Extensions are optional unless both matching files exist. Publish into the invoking channel every time, without deduplication or history. Restrict command use to members with Manage Server permission.
- Support Discord-supported Markdown; YAML definitions may describe message content, multiple embeds, polls, attachments, flags, allowed mentions, and link buttons. Callback buttons are deferred.
- YAML posts may explicitly mention users, roles, `@everyone`, and `@here`. User mentions must use Discord mention syntax or IDs; arbitrary username text does not create a mention.
- Move credentials to environment-based configuration. Rotate credentials embedded in the old source before deployment; they may remain in Git history.

## Final Decisions
- `/post <name>` may include an extension. If both same-name `.md` and `.yaml` files exist, the caller must specify the extension.
- Posts go to the channel where `/post` is invoked. The command requires Manage Server permission.
- Posting is stateless: every invocation sends a new message; no deduplication or history.
- V1 YAML supports message content, multiple embeds, polls, attachments, flags, allowed mentions, and URL buttons. Callback buttons are deferred.
- YAML may explicitly mention users, roles, `@everyone`, and `@here`. User mentions must use Discord mention syntax or IDs; arbitrary username text does not create a mention.
- Only Discord-supported Markdown syntax is guaranteed in message and embed text.
- Approved CalagoAPI metadata correction: the Minecraft extension now declares the documented HungerBridgePy 2.x minimum. MapRes and HungerCore remain unchanged.
