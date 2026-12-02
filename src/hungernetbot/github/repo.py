import re


_REPO_PATTERN = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$')


def parse_repository(value):
    value = value.strip()
    if value.startswith(('https://', 'http://')):
        value = value.split('github.com/', 1)[-1].rstrip('/')
        if value.endswith('.git'):
            value = value[:-4]
    if not _REPO_PATTERN.fullmatch(value):
        raise ValueError('Enter a repository as `owner/name` or a GitHub URL.')
    owner, name = value.split('/', 1)
    return owner.lower(), name.lower()
