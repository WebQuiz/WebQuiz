"""Fresh encryption preserves attempts only when displayed quiz content agrees."""
from types import SimpleNamespace
import unittest

import test_encoding as encoding


class ContentSignatureTests(unittest.TestCase):
    generate = encoding.EncodingTests.generate
    decode = encoding.EncodingTests.decode
    browser = encoding.EncodingTests.browser

    def questions(self, *, text='Original question?', after_text='',
                  item_text='First choice', symbol='I'):
        return [dict(type='input', comparison='string', answer='correct',
                     text=text, after_text=after_text),
                dict(type='multiple', items=[
                    SimpleNamespace(correct='true', text=item_text, symbol=symbol, feedback='First reason'),
                    SimpleNamespace(correct='false', text='Second choice', symbol='II', feedback='Second reason')])]

    def test_unchanged_rebuild_keeps_attempts_but_new_wording_with_same_answer_resets_them(self):
        first = self.generate(self.questions())
        repeated = self.generate(self.questions())
        changed = self.generate(self.questions(text='A different question with the same answer?'))
        original_data = self.decode(first)
        self.assertNotEqual(first, repeated)
        self.assertNotEqual(first.key, repeated.key)
        self.assertEqual(original_data, self.decode(repeated))
        changed_data = self.decode(changed)
        self.assertEqual(original_data['questions'], changed_data['questions'])
        self.assertNotEqual(original_data['contentSignature'], changed_data['contentSignature'])
        self.browser(first, 'crypto_rekey', answer='correct', secondScript=repeated,
                     secondKey=repeated.key, changedContent=False)
        self.browser(first, 'crypto_rekey', answer='correct', secondScript=changed,
                     secondKey=changed.key, changedContent=True)

    def test_digest_covers_visible_title_answersuffix_choices_symbols_and_discussion_body(self):
        def build(**values):
            title = values.pop('title', 'Title')
            discussion = values.pop('discussion', 'Original discussion body.')
            script = self.generate(self.questions(**values), discussions=('Heading',), title=title,
                discussion_list=[SimpleNamespace(heading='Heading', text=discussion)])
            return self.decode(script)['contentSignature']
        original = build()
        self.assertRegex(original, r'\A[0-9a-f]{64}\Z')
        self.assertEqual(original, build())
        for values in [dict(title='New title'), dict(text='New question wording'),
                       dict(after_text='new units'), dict(item_text='Changed choice'),
                       dict(symbol='<strong>I</strong>'), dict(discussion='New discussion body.')]:
            with self.subTest(values=values):
                self.assertNotEqual(original, build(**values))

    def test_private_grade_specifications_do_not_gain_browser_content_metadata(self):
        script = self.generate(self.questions(), marking_mode='grade', marking_api='/record')
        self.assertNotIn('contentSignature', self.decode(script))


if __name__ == '__main__':
    unittest.main()
