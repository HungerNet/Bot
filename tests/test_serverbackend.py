from unittest.mock import Mock

import pytest

from hungernetbot.serverbackend import ServerRuntime


def testHungerBridgeRuntimeProvidesBridgeFeaturesOnly():
    bridge = Mock()
    bridge.isOk.return_value = True
    bridge.getPlayerStats.return_value = {'count': 2, 'players': ['Alex', 'Sam']}
    bridge.runCommand.return_value = 'Done'
    bridge.getCPUStats.return_value = {'load': 0.25}
    bridge.getMemoryStats.return_value = {'heap_used': 1.5}
    bridge.getUptime.return_value = 120000
    bridge.getTPSStats.return_value = {'1m': 19.8}
    bridge.getNetworkStats.return_value = {'bytes_in_per_sec': 1048576, 'bytes_out_per_sec': 2097152}
    bridge.getMSPT.return_value = 45.0
    bridge.getLoadedChunks.return_value = {'total': 10}
    bridge.getLoadedEntities.return_value = {'total': 20}
    runtime = ServerRuntime(config=object(), bridge_client=bridge)

    assert runtime.statusLabel() == 'HungerBridge reachable'
    assert runtime.getPlayerStats() == {'count': 2, 'players': ['Alex', 'Sam']}
    assert runtime.sendCommand('say test') == 'Done'
    assert runtime.calagoapi_enabled is False
    with pytest.raises(RuntimeError, match='require CalagoAPI'):
        runtime.powerAction('restart')

    statistics = runtime.statistics()
    assert statistics['CPU'] == '25.0%'
    assert statistics['RAM'] == '1.50 GiB heap'
    assert statistics['TPS (1m)'] == '19.8'
    assert statistics['Chunks'] == '10'
    assert 'Disk' not in statistics


def testCalagoRuntimeKeepsPanelPowerAndStats():
    panel_server = Mock()
    panel_server.isOnline.return_value = True
    runtime = ServerRuntime(config=object(), panel_server=panel_server)

    assert runtime.statusLabel() == 'Online'
    assert runtime.calagoapi_enabled is True
    runtime.powerAction('restart')
    panel_server.powerAction.assert_called_once_with('restart')
