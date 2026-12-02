from .general import register_general_commands
from .github import register_github_commands
from .posts import register_post_command
from .server import register_server_commands
from .settings import register_settings_commands


def register_commands(bot):
    register_general_commands(bot)
    register_github_commands(bot)
    register_post_command(bot)
    register_server_commands(bot)
    register_settings_commands(bot)
