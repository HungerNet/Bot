import re
from pathlib import Path

from discord import app_commands
from mapres.configloader import loadConfig

from .configclasses.permissions import PermissionConfig


_NODE_PATTERN = re.compile(r'(?:[a-z0-9_-]+|\*)(?:\.(?:[a-z0-9_-]+|\*))*\Z')


class PermissionManager:
    def __init__(self, config_path):
        self.config_path = Path(config_path)
        PermissionConfig.__user_config_path__ = str(self.config_path)
        try:
            config = loadConfig(PermissionConfig, runtime_path=str(self.config_path))
        except Exception as exc:
            raise ValueError(f'Could not read permissions configuration {self.config_path}: {exc}') from exc

        self.users = self._load_principals(config.users, 'users')
        self.roles = self._load_principals(config.roles, 'roles')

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
    def _segments_match(grant_parts, requested_parts):
        if not grant_parts:
            return True
        if grant_parts[0] == '*':
            return PermissionManager._segments_match(grant_parts[1:], requested_parts) or (
                bool(requested_parts)
                and PermissionManager._segments_match(grant_parts, requested_parts[1:])
            )
        return bool(requested_parts) and grant_parts[0] == requested_parts[0] and PermissionManager._segments_match(
            grant_parts[1:], requested_parts[1:],
        )

    @staticmethod
    def _grants(nodes, requested_node):
        requested_parts = requested_node.split('.')
        return any(
            PermissionManager._segments_match(grant.split('.'), requested_parts)
            or '.'.join(requested_parts[:index]) in nodes
            for grant in nodes
            for index in range(1, len(requested_parts) + 1)
        )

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
            if self.client.permissions.allows(interaction, command_path):
                return True

        await interaction.response.send_message(
            'You do not have permission to use this command.',
            ephemeral=True,
        )
        return False