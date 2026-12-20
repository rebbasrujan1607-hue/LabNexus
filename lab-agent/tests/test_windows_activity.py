from pathlib import Path
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import advanced
import windows_activity as win
from client import LabNexusClient
from config import AgentConfig


def test_windows_paths_are_local_and_icon_indices_are_not_executables():
    assert win.path_key(r'C:\Apps\Editor.exe') == r'c:\apps\editor.exe'
    assert win.path_key(r'\\server\share\Editor.exe') is None
    assert win.path_key(r'C:Editor.exe') is None
    assert win._icon_executable(r'"C:\Apps\Editor.exe",0') == r'c:\apps\editor.exe'
    assert win._icon_executable(r'C:\Apps\icons.dll,2') is None
    assert win._product_label('Editor (User)') == 'editor'
    assert win._within_install(r'c:\apps\editor.exe', r'C:\Apps')
    assert not win._within_install(r'c:\apps-other\editor.exe', r'C:\Apps')
    assert not win._within_install(r'c:\apps\editor.exe', 'C:/')


def test_exact_executable_identity_and_incomplete_enumeration():
    items = [{'source': 'installed', 'process_key': 'editor.exe', '_windows_executable': r'c:\apps\editor.exe'},
             {'source': 'installed', 'process_key': 'other.exe', '_windows_executable': r'c:\apps\other.exe'},
             {'source': 'installed', 'process_key': 'hidden.exe', '_windows_executable': r'c:\apps\hidden.exe'}]
    win.classify_processes(items, [('Editor.exe', r'C:\Apps\Editor.exe'),
                                  ('other.exe', r'C:\Unrelated\other.exe'), ('hidden.exe', None)], True)
    assert [i['running_state'] for i in items] == ['running', 'not_running', 'unknown']
    win.classify_processes(items, [('Editor.exe', r'C:\Apps\Editor.exe')], False)
    assert [i['running_state'] for i in items] == ['running', 'unknown', 'unknown']


def test_windows_partial_activity_can_still_confirm_inactive(monkeypatch):
    monkeypatch.setattr(advanced.platform, 'system', lambda: 'Windows')
    monkeypatch.setattr(advanced, '_window_activity', lambda: ({1}, {1}, 'available'))
    processes = [(1, 'editor.exe')] + [(i + 2, f'worker{i}.exe') for i in range(305)]
    monkeypatch.setattr(win, 'process_snapshot', lambda: processes)
    monkeypatch.setattr(advanced.psutil, 'Process', lambda pid: SimpleNamespace(exe=lambda: r'C:\Apps\Editor.exe'))
    software = [{'source': 'installed', 'process_key': 'editor.exe', '_windows_executable': r'c:\apps\editor.exe'},
                {'source': 'installed', 'process_key': 'other.exe', '_windows_executable': r'c:\apps\other.exe'},
                {'source': 'installed', 'process_key': None}]
    issues = []
    activity, state = advanced._activity(software, issues)
    assert len(activity) == 300 and state == 'partial' and 'activity_limit' in issues
    assert [i.get('running_state') for i in software] == ['running', 'not_running', None]
    assert 'process_identity_unavailable' in issues


def test_windows_paths_never_leave_agent(monkeypatch):
    client = LabNexusClient(AgentConfig(server_url='http://localhost:8000', computer_code='TEST'))
    sent = []
    monkeypatch.setattr(client, '_post', lambda path, payload: sent.append(payload) or {'accepted': 1})
    client.send_diagnostics([{}], {'software': [{'name': 'Editor', '_windows_executable': r'C:\Private\editor.exe'}],
                                   'activity': [], 'activity_issues': []}, True)
    assert '_windows_executable' not in sent[0]['telemetry']['software'][0]


@pytest.mark.skipif(os.name != 'nt', reason='requires the Windows Toolhelp API')
def test_native_windows_snapshot_contains_current_process():
    snapshot = win.process_snapshot()
    assert snapshot is not None
    assert any(pid == os.getpid() and name.lower().endswith('.exe') for pid, name in snapshot)
