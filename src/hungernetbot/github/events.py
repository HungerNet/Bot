import re
from datetime import datetime, timezone

import discord
from mapres import res


PRERELEASE_WORD = re.compile(r'-(dev|alpha|beta)(?![a-z])')
FAILED_CONCLUSIONS = {'failure', 'timed_out', 'startup_failure'}


def isFailedWorkflow(event, payload):
    return (
        event == 'workflow_run'
        and (payload.get('workflow_run') or {}).get('conclusion') in FAILED_CONCLUSIONS
    )


def buildEventEmbed(event, payload, owner_id):
    entry = EVENT_BUILDERS.get(event)
    if entry is None:
        return None, None
    category, builder = entry
    embed, notify_owner = builder(payload)
    if embed is None:
        return category, None
    if notify_owner and owner_id:
        description = embed.description or ''
        embed.description = f'{description}\n\n<@{owner_id}>' if description else f'<@{owner_id}>'
    return category, embed


def _build_issue(payload):
    action = payload.get('action')
    if action not in {'opened', 'closed', 'reopened'}:
        return None, False
    issue = payload.get('issue') or {}
    number = issue.get('number', '?')
    title = issue.get('title') or '(no title)'
    if action == 'opened':
        label, color = res(':issue: Issue opened'), 0x2DA44E
    elif action == 'reopened':
        label, color = res(':issue: Issue reopened'), 0x2DA44E
    elif issue.get('state_reason') == 'completed':
        label, color = res(':success: Issue completed'), 0x8250DF
    else:
        label, color = res(':failure: Issue closed'), 0x6E7781
    body = issue.get('body') if action == 'opened' else None
    embed = _base_embed(payload, f'{label} · #{number} {title}', None, color, body)
    _add_labels(embed, issue.get('labels'))
    return embed, False


def _build_pull_request(payload):
    action = payload.get('action')
    supported = {'opened', 'closed', 'reopened', 'ready_for_review', 'review_requested'}
    if action not in supported:
        return None, False
    pull = payload.get('pull_request') or {}
    number = pull.get('number', '?')
    title = pull.get('title') or '(no title)'
    merged = bool(pull.get('merged'))
    draft = bool(pull.get('draft'))
    if action == 'opened':
        label = res(':pull_request: Draft pull request opened') if draft else res(':pull_request: Pull request opened')
        color = 0x6E7781 if draft else 0x2DA44E
    elif action == 'reopened':
        label, color = res(':pull_request: Pull request reopened'), 0x2DA44E
    elif action == 'ready_for_review':
        label, color = res(':success: Pull request ready for review'), 0x2DA44E
    elif action == 'review_requested':
        reviewer = (payload.get('requested_reviewer') or {}).get('login')
        review_label = res(':review: Review requested')
        label = f'{review_label}: {reviewer}' if reviewer else review_label
        color = 0x0969DA
    elif merged:
        label, color = res(':success: Pull request merged'), 0x8250DF
    else:
        label, color = res(':failure: Pull request closed'), 0xCF222E

    body = pull.get('body') if action == 'opened' else None
    sha = (pull.get('head') or {}).get('sha')
    embed = _base_embed(payload, f'{label} · #{number} {title}', None, color, _appendSha(body, sha, _commitUrl(payload, sha)))
    head = (pull.get('head') or {}).get('ref')
    base = (pull.get('base') or {}).get('ref')
    if head and base:
        embed.add_field(name='Branches', value=f'`{head}` → `{base}`', inline=True)
    changed = pull.get('changed_files')
    if changed is not None:
        additions = pull.get('additions') or 0
        deletions = pull.get('deletions') or 0
        embed.add_field(
            name='Changes',
            value=f'{changed} files · +{additions} / -{deletions}',
            inline=True,
        )
    _add_labels(embed, pull.get('labels'))
    return embed, False


def _build_review(payload):
    if payload.get('action') != 'submitted':
        return None, False
    review = payload.get('review') or {}
    pull = payload.get('pull_request') or {}
    state = (review.get('state') or '').lower()
    if state == 'approved':
        label, color = res(':success: Review approved'), 0x2DA44E
    elif state == 'changes_requested':
        label, color = res(':status_warning: Changes requested'), 0xBF8700
    elif state == 'commented' and (review.get('body') or '').strip():
        label, color = 'Review comment', 0x0969DA
    else:
        return None, False
    title = pull.get('title') or '(no title)'
    number = pull.get('number', '?')
    sha = review.get('commit_id')
    embed = _base_embed(payload, f'{label} on #{number} {title}', None, color, _appendSha(review.get('body'), sha, _commitUrl(payload, sha)))
    return embed, False


def _build_push(payload):
    ref = payload.get('ref') or ''
    if ref.startswith('refs/tags/'):
        return None, False

    branch = ref.removeprefix('refs/heads/') or '?'
    if PRERELEASE_WORD.search(branch.rsplit('/', 1)[-1].lower()):
        return None, False

    commits = payload.get('commits') or []
    created = bool(payload.get('created'))
    deleted = bool(payload.get('deleted'))
    forced = bool(payload.get('forced'))

    # Ignore automated version bump commits from GitHub Actions
    sender = payload.get('sender') or {}
    sender_login = (sender.get('login') or '').lower()

    if (
        sender_login == 'github-actions[bot]'
        and commits
        and all(
            (commit.get('message') or '').lower().startswith('chore: bump version to ')
            for commit in commits
        )
    ):
        return None, False

    if not commits and not (created or deleted):
        return None, False

    if deleted:
        label, color = f'Branch `{branch}` deleted', 0xCF222E
    elif created:
        label, color = f'Branch `{branch}` created', 0x2DA44E
    elif forced:
        label, color = f'Force push to `{branch}`', 0xBF8700
    else:
        count = len(commits)
        suffix = 's' if count != 1 else ''
        label, color = f'{count} commit{suffix} pushed to `{branch}`', 0x0969DA

    if deleted:
        label = res(f':failure: {label}')
    elif forced:
        label = res(f':status_warning: {label}')
    else:
        label = res(f':push: {label}')

    lines = []
    for commit in commits[:10]:
        message = (commit.get('message') or '').splitlines()
        message = message[0] if message else '(no message)'
        full_sha = commit.get('id') or ''
        sha = full_sha[:7]
        url = commit.get('url')
        sha_text = f'[`{sha}`]({url})' if sha and url else f'`{sha}`' if sha else None
        lines.append(
            f'{_truncate(message, 90)} · {sha_text}'
            if sha_text
            else _truncate(message, 90)
        )

    if len(commits) > 10:
        lines.append(f'And {len(commits) - 10} more commit(s)')

    embed = _base_embed(payload, label, None, color, '\n'.join(lines) or None)
    return embed, False


def _build_release(payload):
    if payload.get('action') != 'published':
        return None, False
    release = payload.get('release') or {}
    tag = release.get('tag_name') or '?'
    repo_name = (payload.get('repository') or {}).get('name') or 'repository'
    label = res(f':release: {repo_name} `{tag}` published')
    return _base_embed(payload, label, None, 0x8250DF, release.get('body')), False


def getReleaseChannel(payload):
    release = payload.get('release') or {}
    word = PRERELEASE_WORD.search((release.get('tag_name') or '').lower())
    if word:
        return word.group(1)
    # A prerelease whose tag does not say which kind, such as "v2.0-rc1".
    return 'beta' if release.get('prerelease') else 'stable'


def _build_workflow(payload):
    if payload.get('action') != 'completed':
        return None, False
    workflow = payload.get('workflow_run') or {}
    conclusion = (workflow.get('conclusion') or 'completed').lower()
    name = workflow.get('name') or 'Workflow'
    branch = workflow.get('head_branch') or '?'
    if name == 'Versioned Release' and conclusion == 'success':
        return None, False
    icons = {
        'success': (res(':success:'), 0x2DA44E),
        'failure': (res(':failure:'), 0xCF222E),
        'cancelled': (res(':status_warning:'), 0x6E7781),
        'timed_out': (res(':status_warning:'), 0xCF222E),
        'action_required': (res(':status_warning:'), 0xBF8700),
        'neutral': (res(':workflow:'), 0x6E7781),
        'skipped': (res(':workflow:'), 0x6E7781),
        'stale': (res(':workflow:'), 0x6E7781),
    }
    icon, color = icons.get(conclusion, (res(':workflow:'), 0x6E7781))
    embed = _base_embed(
        payload,
        f'{icon} {name} {conclusion} on `{branch}`',
        None,
        color,
        None,
    )
    head_commit = workflow.get('head_commit') or {}
    message = (head_commit.get('message') or '').splitlines()
    if message:
        embed.add_field(name='Commit', value=_truncate(message[0], 1024), inline=False)
    sha = workflow.get('head_sha')
    if sha:
        embed.description = _appendSha(embed.description, sha, _commitUrl(payload, sha))
    event_name = workflow.get('event')
    if event_name:
        embed.add_field(name='Trigger', value=f'`{event_name}`', inline=True)
    return embed, conclusion in FAILED_CONCLUSIONS


EVENT_BUILDERS = {
    'issues': ('issues', _build_issue),
    'pull_request': ('pulls', _build_pull_request),
    'pull_request_review': ('reviews', _build_review),
    'push': ('pushes', _build_push),
    'release': ('releases', _build_release),
    'workflow_run': ('ci', _build_workflow),
}


def _base_embed(payload, title, url, color, description):
    repo = payload.get('repository') or {}
    sender = payload.get('sender') or payload.get('pusher') or {}
    name = sender.get('login') or sender.get('name') or 'GitHub'
    repo_name = repo.get('name') or 'repository'
    embed = discord.Embed(
        title=_truncate(title, 256),
        url=url,
        color=color,
        timestamp=_parse_time(payload.get('updated_at') or payload.get('created_at')),
        description=_truncate(description, 4000) if description else None,
    )
    embed.set_author(name=f'{name} · {repo_name}', url=sender.get('html_url'), icon_url=sender.get('avatar_url'))
    embed.set_footer(text=repo.get('full_name') or repo_name)
    return embed


def _commitUrl(payload, sha):
    if not isinstance(sha, str) or not sha:
        return None
    repo = payload.get('repository') or {}
    base_url = repo.get('html_url')
    if not base_url:
        owner = (repo.get('owner') or {}).get('login')
        name = repo.get('name')
        if owner and name:
            base_url = f'https://github.com/{owner}/{name}'
    return f'{base_url}/commit/{sha}' if base_url else None


def _appendSha(description, sha, url=None):
    if not isinstance(sha, str) or not sha:
        return description
    short_sha = sha[:7]
    line = f'Commit: [`{short_sha}`]({url})' if url else f'Commit: `{short_sha}`'
    if not description:
        return line
    return f'{description}\n\n{line}'


def _add_labels(embed, labels):
    names = [label.get('name') for label in labels or [] if label.get('name')]
    if names:
        embed.add_field(name='Labels', value=_truncate(', '.join(f'`{name}`' for name in names), 1024), inline=False)


def _parse_time(value):
    if not value:
        return datetime.now(timezone.utc)
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (AttributeError, ValueError):
        return datetime.now(timezone.utc)


def _truncate(value, limit):
    if len(value) <= limit:
        return value
    return value[:limit - 1] + '…'
