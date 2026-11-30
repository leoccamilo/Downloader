import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import dump_multiple_enms as dump


class FakeResponse:
    def __init__(self, blocks, **headers):
        self.blocks = blocks
        self.headers = headers
        self.closed = False

    def iter_content(self, size):
        yield from self.blocks

    def close(self):
        self.closed = True


def enm_file(response, name='export.zip'):
    from enmscripting.common.file import FileResult

    handler = SimpleNamespace(
        _command_download=lambda application_id, file_id: response,
        _file_path_and_name=lambda response, file_id, directory: str(Path(directory) / name),
    )
    return FileResult('test-app', 'test-file', handler)


class DumpDownloadTests(unittest.TestCase):
    def test_enm_run_streams_progress_for_the_saved_file(self):
        log = io.StringIO()
        response = FakeResponse([b'ab', b'cde'], **{'Content-Length': '5'})
        export_response = SimpleNamespace(is_command_result_available=lambda: True,
                                          get_output=lambda: ['Job ID 123'])
        status_response = SimpleNamespace(is_command_result_available=lambda: True,
                                          get_output=lambda: ['COMPLETED'])
        download_response = SimpleNamespace(has_files=lambda: True, files=lambda: [enm_file(response)])
        terminal = SimpleNamespace(execute=lambda command, *_: (
            status_response if '--status' in command else
            download_response if '--download' in command else export_response))
        session = SimpleNamespace(terminal=lambda: terminal)
        with tempfile.TemporaryDirectory() as directory:
            mo_list = Path(directory) / 'mos.txt'
            mo_list.touch()
            with patch('enmscripting.open', return_value=session), patch('enmscripting.close'), \
                 patch.object(dump, 'DOWNLOAD_PROGRESS_INTERVAL', 0), redirect_stdout(log):
                result = dump.process_enm({'id': 'ENMTEST', 'url': 'https://enm.example', 'username': 'test'},
                                          'cmedit export -jn test', directory, str(mo_list), True)
            self.assertEqual(result, 'OK TEST: Success (1 file(s) downloaded)')
            self.assertEqual((Path(directory) / 'export.zip').read_bytes(), b'abcde')
        events = [json.loads(line.split('=', 1)[1]) for line in log.getvalue().splitlines()
                  if line.startswith('ENM_DOWNLOAD=')]
        active = [event for event in events if event['stage'] == 'downloading']
        self.assertEqual([(event['received'], event['total']) for event in active], [(0, 5), (2, 5), (5, 5)])
        self.assertEqual(events[-1]['enm'], 'ENMTEST')
        self.assertEqual(events[-1]['stage'], 'complete')
        self.assertTrue(response.closed)

    def test_compressed_transport_total_is_unknown_for_decoded_bytes(self):
        response = FakeResponse([b'content'], **{'Content-Length': '20', 'Content-Encoding': 'gzip'})
        events = []
        with tempfile.TemporaryDirectory() as directory:
            dump.download_file(enm_file(response), directory, lambda *event: events.append(event))
            self.assertEqual((Path(directory) / 'export.zip').read_bytes(), b'content')
        self.assertEqual(events[0], ('downloading', 'export.zip', 0, None))
        self.assertEqual(events[-1][:4], ('complete', 'export.zip', 7, None))
        self.assertTrue(response.closed)

    def test_short_transfer_discards_the_partial_file_and_keeps_previous_export(self):
        response = FakeResponse([b'ab'], **{'Content-Length': '5'})
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'export.zip'
            target.write_bytes(b'old content')
            with self.assertRaisesRegex(OSError, 'received 2 of 5 bytes'):
                dump.download_file(enm_file(response), directory, lambda *_: None)
            self.assertEqual(target.read_bytes(), b'old content')
            self.assertEqual(list(Path(directory).iterdir()), [target])
        self.assertTrue(response.closed)

    def test_public_download_still_works_when_streaming_api_is_unavailable(self):
        def download(directory):
            (Path(directory) / 'export.zip').write_bytes(b'saved by library')

        events = []
        with tempfile.TemporaryDirectory() as directory:
            dump.download_file(SimpleNamespace(download=download), directory, lambda *event: events.append(event))
            self.assertEqual((Path(directory) / 'export.zip').read_bytes(), b'saved by library')
        self.assertEqual(events, [('complete', 'export.zip', 16)])


if __name__ == '__main__':
    unittest.main()
