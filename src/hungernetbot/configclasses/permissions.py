from mapres import datamap


@datamap.braces.config(recursive=True)
class PermissionConfig:
    __user_config_path__ = './data/permissions.yaml'
    __default_config_path__ = 'defaultconfigs/permissions.yaml'

    users: dict = 'users'
    roles: dict = 'roles'


class fallbacks:
    users = {}
    roles = {}