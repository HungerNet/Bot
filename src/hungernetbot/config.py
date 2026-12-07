import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class EnvironmentSettings:
    webhook_host: str
    webhook_port: int
    database_path: Path
    posts_directory: Path

    @classmethod
    def fromEnvironment(cls):
        try:
            return cls(
                webhook_host=os.environ.get('WEBHOOK_HOST', '0.0.0.0'),
                webhook_port=int(
                os.environ.get('WEBHOOK_PORT', os.environ.get('SERVER_PORT', '8000'))
                ),
                database_path=Path(os.environ.get('DATABASE_PATH', './data/hungernetbot.sqlite3')),
                posts_directory=Path(os.environ.get('POSTS_DIRECTORY', './posts')),
            )
        except ValueError as exc:
            raise ValueError(f'Invalid integer configuration value: {exc}') from exc

