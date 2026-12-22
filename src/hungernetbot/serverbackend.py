from datetime import timedelta


class ServerRuntime:
    def __init__(self, config, panel_server=None, bridge_client=None):
        self.config = config
        self.panel_server = panel_server
        self.bridge_client = bridge_client

    @property
    def calagoapi_enabled(self):
        return self.panel_server is not None

    def isOnline(self):
        if self.panel_server is not None:
            return self.panel_server.isOnline()
        return self.bridge_client.isOk()

    def statusLabel(self):
        if self.panel_server is not None:
            return 'Online' if self.panel_server.isOnline() else 'Offline'
        return 'HungerBridge reachable' if self.bridge_client.isOk() else 'HungerBridge unavailable'

    def getPlayerStats(self):
        if self.panel_server is not None:
            players = self.panel_server.bridge.getPlayers()
            if isinstance(players, dict):
                players = players.get('players', [])
            if not isinstance(players, list):
                players = [str(players)] if players else []
            return {'count': self.panel_server.bridge.getPlayerCount(), 'players': players}
        return self.bridge_client.getPlayerStats()

    def sendCommand(self, command, show_console=False):
        if self.panel_server is not None:
            if self.config.minecraft_server:
                return self.panel_server.sendCommand(command, show_console=show_console)
            self.panel_server.sendCommand(command)
            return 'Command sent. The panel does not return its output.'
        return self.bridge_client.runCommand(command, show_console=show_console)

    def powerAction(self, action):
        if self.panel_server is None:
            raise RuntimeError('Power actions require CalagoAPI for this server.')
        return self.panel_server.powerAction(action)

    def statistics(self):
        if self.panel_server is not None:
            self.panel_server.refresh()
            return {
                'status': self.panel_server.getStatus() == 'running',
                'CPU': f'{self.panel_server.getCPU()}%',
                'RAM': f'{self.panel_server.getRAM(gb=True)} GiB',
                'Disk': f'{self.panel_server.getDisk(gb=True)} GiB',
                'Network': (
                    f'In {self.panel_server.getNetworkIn()} MiB · '
                    f'Out {self.panel_server.getNetworkOut()} MiB'
                ),
                'Uptime': self.panel_server.getUptime(formatted=True),
                'TPS (1m)': str(self.panel_server.bridge.getTPS('1m')),
            }

        def read(method, *args, **kwargs):
            try:
                return method(*args, **kwargs)
            except Exception:
                return None

        cpu_stats = read(self.bridge_client.getCPUStats) or {}
        memory_stats = read(self.bridge_client.getMemoryStats, unit='gib') or {}
        uptime_ms = read(self.bridge_client.getUptime)
        tps = read(self.bridge_client.getTPSStats) or {}
        network = read(self.bridge_client.getNetworkStats) or {}
        chunks = read(self.bridge_client.getLoadedChunks) or {}
        entities = read(self.bridge_client.getLoadedEntities) or {}
        mspt = read(self.bridge_client.getMSPT)
        cpu = cpu_stats.get('load')
        memory = memory_stats.get('heap_used')
        fields = {
            'status': self.statusLabel(),
            'RAM': f'{memory:.2f} GiB heap' if memory is not None else None,
            'CPU': f'{cpu * 100:.1f}%' if cpu is not None else None,
            'Network': (
                f'In {network["bytes_in_per_sec"] / 1048576:.2f} MiB/s · '
                f'Out {network["bytes_out_per_sec"] / 1048576:.2f} MiB/s'
                if network.get('bytes_in_per_sec') is not None
                and network.get('bytes_out_per_sec') is not None
                else None
            ),
            'Uptime': str(timedelta(milliseconds=uptime_ms)) if uptime_ms is not None else None,
            'TPS (1m)': str(tps.get('1m')) if tps.get('1m') is not None else None,
            'MSPT': str(mspt) if mspt is not None else None,
            'Chunks': str(chunks.get('total')) if chunks.get('total') is not None else None,
            'Entities': str(entities.get('total')) if entities.get('total') is not None else None,
        }
        return {key: value for key, value in fields.items() if value is not None}

    def close(self):
        if self.panel_server is not None and self.config.minecraft_server:
            self.panel_server.closeBridge()
        if self.bridge_client is not None:
            self.bridge_client.close()
