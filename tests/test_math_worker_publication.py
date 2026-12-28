"""Numerical workers follow quizzes through atomic publication and refresh."""
import hashlib
from pathlib import Path
import re
import unittest
from unittest.mock import patch
import test_author_tools_pipeline as pipeline
import webquiz_author as author

class MathWorkerPublicationTests(unittest.TestCase):
    setUp = pipeline.PipelineTests.setUp
    build = pipeline.PipelineTests.build

    def test_numeric_worker_is_immutable_public_and_survives_refresh(self):
        xml=pipeline.PLAIN.replace('comparison="string"','comparison="expression"').replace('>yes<','>2<')
        build=self.build(xml)
        html=build.html_path.read_text()
        match=re.search(r'<meta name="webquiz-math-worker" content="([^"]+)"',html)
        self.assertIsNotNone(match)
        path=Path(match[1]);source=pipeline.ROOT/'webquiz/webquiz-math-worker.js'
        self.assertEqual(path.read_bytes(),source.read_bytes())
        self.assertIn(hashlib.sha256(source.read_bytes()).hexdigest(),path.name)
        self.assertIn(path.resolve(),build.public_outputs)
        self.assertIn('type="application/x-webquiz-mathjs"',html)
        self.assertIn(path.as_posix(),author.public_files(build,preview_assets=True))
        self.assertEqual(author.preview_files(build),author.public_files(build,preview_assets=True))

    def no_worker(self, xml):
        build=self.build(xml)
        self.assertNotIn('<meta name="webquiz-math-worker"',build.html_path.read_text())
        self.assertFalse(any('math-worker-' in p.name for p in build.public_outputs))

    def test_text_quiz_has_no_worker(self):
        self.no_worker(pipeline.PLAIN)

    def test_external_quiz_has_no_worker(self):
        self.no_worker(pipeline.PLAIN.replace('<webquiz>','<webquiz marking_mode="grade" marking_api="/mark">'))

    def test_scorm_manifest_includes_the_same_origin_worker(self):
        xml=pipeline.PLAIN.replace('comparison="string"','comparison="expression"').replace('>yes<','>2<')
        build=self.build(xml)
        files=author.scorm_files(build)
        workers=[name for name in files if '/math-worker-' in name]
        self.assertEqual(len(workers),1)
        self.assertIn(workers[0],files['quiz.html'].decode())
        self.assertIn(workers[0],files['imsmanifest.xml'].decode())

    def test_failed_formatter_preserves_existing_worker_and_page(self):
        numeric=pipeline.PLAIN.replace('comparison="string"','comparison="expression"').replace('>yes<','>2<')
        self.build(numeric)
        before={p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        with patch('webquiz_layout.write_web_page',side_effect=ValueError('formatter failed')):
            with self.assertRaisesRegex(ValueError,'formatter failed'):
                self.build(numeric)
        self.assertEqual(before,{p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
