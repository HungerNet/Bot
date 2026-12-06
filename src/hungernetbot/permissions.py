import re
from pathlib import Path

import yaml
from discord import app_commands


_NODE_PATTERN = re.compile(r'[a-z0-9_-]+(?:\.[a-z0-9_-]+)*\Z')


class PermissionManager:
    def __init__(self, config_path):
        self.config_path = Path(config_path)
        if not self.config_path.exists():
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            default_path = Path(__file__).parent / 'defaultconfigs' / 'permissions.yaml'
            self.config_path.write_text(default_path.read_text(encoding='utf-8'), encoding='utf-8')
        self.users, self.roles = self._load()

    def _load(self):
        try:
            data = yaml.safe_load(self.config_path.read_text(encoding='utf-8'))
        except (OSError, yaml.YAMLError) as exc:
            raise ValueError(f'Could not read permissions configuration {self.config_path}: {exc}') from exc

        if not isinstance(data, dict) or set(data) - {'users', 'roles'}:
            raise ValueError(f'{self.config_path} must contain only users and roles mappings')

        users = self._load_principals(data.get('users', {}), 'users')
        roles = self._load_principals(data.get('roles', {}), 'roles')
        return users, roles

    def _load_principals(self, entries, principal_type):
        if not isinstance(entries, dict):
            raise ValueError(f'{self.config_path} {principal_type} must be a mapping')

        principals = {}
        for principal_id, nodes in entries.items():
            if isinstance(principal_id, bool) or not str(principal_id).isdigit() or int(principal_id) <= 0:
                raise ValueError(f'{self.config_path} {principal_type} IDs must be positive Discord IDs')
            if not isinstance(nodes, list):
                raise ValueError(f'{self.config_path} {principal_type}[{principal_id}] must be a list of permission nodes')
            for node in nodes:
                if not isinstance(node, str) or not _NODE_PATTERN.fullmatch(node):
                    raise ValueError(f'{self.config_path} contains an invalid permission node: {node!r}')
            principals[str(principal_id)] = set(nodes)
        return principals

    @staticmethod
    def _grants(nodes, requested_node):
        parts = requested_node.split('.')
        return any('.'.join(parts[:index]) in nodes for index in range(1, len(parts) + 1))

    def allows(self, interaction, requested_node):
        guild = interaction.guild
        user = interaction.user
        if guild is not None:
            if getattr(guild, 'owner_id', None) == user.id:
                return True
            if getattr(getattr(user, 'guild_permissions', None), 'administrator', False):
                return True

        if self._grants(self.users.get(str(user.id), set()), requested_node):
            return True
        return any(
            self._grants(self.roles.get(str(role.id), set()), requested_node)
            for role in getattr(user, 'roles', ())
        )


class PermissionCommandTree(app_commands.CommandTree):
    async def interaction_check(self, interaction):
        command = interaction.command
        if command is not None:
            command_path = '.'.join(command.qualified_name.split())
            if self.client.permissions.allows(interaction, f'commands.{command_path}'):
                return True

        await interaction.response.send_message(
            'You do not have permission to use this command.',
            ephemeral=True,
        )
        return False