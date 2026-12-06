import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
from discord.ext import commands

from hungernetbot.permissions import PermissionCommandTree, PermissionManager


def _interaction(user_id, role_ids=(), guild=None, administrator=False, manage_guild=False):
    return SimpleNamespace(
        guild=guild,
        user=SimpleNamespace(
            id=user_id,
            roles=[SimpleNamespace(id=role_id) for role_id in role_ids],
            guild_permissions=SimpleNamespace(
                administrator=administrator,
                manage_guild=manage_guild,
            ),
        ),
    )


def testPermissionManagerCreatesEmptyDenyByDefaultConfig(tmp_path):
    manager = PermissionManager(tmp_path / 'permissions.yaml')

    assert manager.users == {}
    assert manager.roles == {}
    assert not manager.allows(_interaction(123), 'commands.ping')


def testPermissionManagerMatchesUserOrRoleAndInheritsParentNodes(tmp_path):
    config_path = tmp_path / 'permissions.yaml'
    config_path.write_text(
        'users:\n  "123":\n    - commands.github.link\n'
        'roles:\n  "456":\n    - commands.smp.admin\n',
        encoding='utf-8',
    )
    manager = PermissionManager(config_path)

    assert manager.allows(_interaction(123), 'commands.github.link')
    assert not manager.allows(_interaction(123), 'commands.github.unlink')
    assert manager.allows(_interaction(999, [456]), 'commands.smp.admin.run')
    assert not manager.allows(_interaction(999, [456]), 'commands.smp.power')


def testOnlyServerOwnerAndAdministratorBypassYaml(tmp_path):
    manager = PermissionManager(tmp_path / 'permissions.yaml')
    guild = SimpleNamespace(owner_id=1)

    assert manager.allows(_interaction(1, guild=guild), 'commands.anything')
    assert manager.allows(
        _interaction(2, guild=SimpleNamespace(owner_id=1), administrator=True),
        'commands.anything',
    )
    assert not manager.allows(
        _interaction(3, guild=SimpleNamespace(owner_id=1), manage_guild=True),
        'commands.anything',
    )


def testPermissionCommandTreeChecksQualifiedCommandPath(tmp_path):
    manager = PermissionManager(tmp_path / 'permissions.yaml')
    manager.roles['456'] = {'commands.github'}
    bot = commands.Bot(
        command_prefix='!',
        intents=discord.Intents.none(),
        tree_cls=PermissionCommandTree,
    )
    bot.permissions = manager
    interaction = _interaction(123, [456])
    interaction.command = SimpleNamespace(qualified_name='github link')
    interaction.response = SimpleNamespace(send_message=AsyncMock())

    assert asyncio.run(bot.tree.interaction_check(interaction))

    interaction.user.roles = []
    assert not asyncio.run(bot.tree.interaction_check(interaction))
    interaction.response.send_message.assert_awaited_once_with(
        'You do not have permission to use this command.',
        ephemeral=True,
    )