"""Verify the accessibility library before executing it."""
import base64
import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import axe_asset

class AccessibilityAssetTests(unittest.TestCase):
    def test_corrupt_cached_archive_is_rejected_without_network(self):
        with tempfile.TemporaryDirectory() as temporary:
            (Path(temporary)/('axe-core-'+axe_asset.VERSION+'.tgz')).write_bytes(b'bad')
            with patch.object(axe_asset.urllib.request,'urlopen',side_effect=AssertionError('network')):
                with self.assertRaisesRegex(ValueError,'checksum'):
                    axe_asset.source(temporary)

    def test_verified_archive_uses_expected_member(self):
        stream=io.BytesIO()
        with tarfile.open(fileobj=stream,mode='w:gz') as archive:
            contents=b'window.testAccessibilityLibrary=true;'
            member=tarfile.TarInfo('package/axe.min.js');member.size=len(contents)
            archive.addfile(member,io.BytesIO(contents))
        data=stream.getvalue()
        with tempfile.TemporaryDirectory() as temporary:
            (Path(temporary)/('axe-core-'+axe_asset.VERSION+'.tgz')).write_bytes(data)
            with patch.object(axe_asset,'INTEGRITY',base64.b64encode(hashlib.sha512(data).digest()).decode()), \
                 patch.object(axe_asset.urllib.request,'urlopen',side_effect=AssertionError('network')):
                self.assertEqual(axe_asset.source(temporary),contents.decode())

if __name__=='__main__':unittest.main()
