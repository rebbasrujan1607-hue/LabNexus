from pathlib import Path
import os
import sys
from types import SimpleNamespace

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent
import application_icons as icons


def test_windows_dynamic_executables_take_priority_over_activity(monkeypatch):
    raw = icons._png(Image.new('RGBA', (64, 64), 'blue'))
    monkeypatch.setattr(icons, '_sources', {})
    monkeypatch.setattr(icons, '_source_time', 0)
    monkeypatch.setattr(icons, '_cache', {})
    monkeypatch.setattr(icons, 'discover', lambda _: [])
    monkeypatch.setattr(icons, '_associated_processes', lambda: {})
    monkeypatch.setattr(icons, '_installed_windows_executable',
                        lambda item: icons.Source(item['name'], 'editor.exe', item['_windows_executable']))
    monkeypatch.setattr(icons, '_windows_extract', lambda source: raw)
    software = [{'name': f'New App {i}', 'category': 'desktop', 'source': 'installed',
                 '_windows_executable': f'C:\\Apps\\app{i}.exe'} for i in range(80)]
    assert icons.attach_icons(software, [], 'Windows')
    assert all(item.get('icon_sha256') for item in software)


def test_collection_requires_opt_in_and_reports_upload_failure(monkeypatch):
    def data():
        return {'software': [{'name': 'Editor', 'category': 'desktop'}], 'activity': []}
    client = SimpleNamespace(sync_icons=lambda blobs: (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr(icons, 'attach_icons', lambda *_: pytest.fail('must not extract without consent'))
    disabled = data()
    agent.collect_application_icons(disabled, False, client, 'Windows')
    assert disabled['icon_collection']['state'] == 'disabled'
    def extract(software, activity, system, **kwargs):
        software[0]['icon_sha256'] = 'a' * 64
        return {'a' * 64: b'png'}
    monkeypatch.setattr(icons, 'attach_icons', extract)
    failed = data()
    agent.collect_application_icons(failed, True, client, 'Windows')
    assert failed['icon_collection']['state'] == 'upload_failed'
    assert 'icon_sha256' not in failed['software'][0]
    client.sync_icons = lambda blobs: set(blobs)
    good = data()
    agent.collect_application_icons(good, True, client, 'Windows')
    assert good['icon_collection']['state'] == 'available'
    assert good['icon_collection']['desktop_with_icons'] == 1


@pytest.mark.skipif(os.name != 'nt', reason='requires native Windows icon APIs')
def test_windows_native_executable_icon():
    raw = icons._windows_extract(icons.Source('Python', None, sys.executable))
    assert raw
    from io import BytesIO
    with Image.open(BytesIO(raw)) as image:
        assert image.size == (64, 64) and image.getchannel('A').getextrema()[1] > 0
