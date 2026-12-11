from mapres import datamap


@datamap.braces.config(recursive=True)
class ApplicationConfig:
    __user_config_path__ = './data/config.yaml'
    __default_config_path__ = 'defaultconfigs/config.yaml'

    calagoapi: dict | bool = 'calagoapi'
    bot: dict = 'bot'
    webhook_secrets: dict = 'webhook-secrets'
    feast_and_famine: dict | bool = 'feast-and-famine'


class fallbacks:
    calagoapi = False
    bot = {}
    webhook_secrets = {}
    feast_and_famine = False