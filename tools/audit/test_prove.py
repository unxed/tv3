import importlib.util
import hashlib
import json
import os
import tempfile
import unittest


HERE = os.path.dirname(__file__)
SPEC = importlib.util.spec_from_file_location('prove', os.path.join(HERE, 'prove.py'))
prove = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prove)


class ProveTests(unittest.TestCase):
    def test_window_hash_matches_audit_window_serialization(self):
        tokens = ('left', ':=', 'right')
        expected = hashlib.sha256(repr(tokens).encode()).hexdigest()
        self.assertEqual(expected, prove.window_hash(tokens))

    def test_source_proof_requires_every_identifier_and_literal(self):
        ids, literals = prove.cpp_terms('int row = 42; const char *name = "ok";')
        self.assertEqual('source', prove.verify(['row', '=', '42', ';', 'name', ':=', "'ok'"], ids, literals))
        with self.assertRaisesRegex(ValueError, 'unproved'):
            prove.verify(['row', 'missing_name'], ids, literals)

    def test_source_proof_is_scoped_to_cited_lines(self):
        text = 'int unrelated;\nint wanted = 42;\n'
        ids, literals = prove.cpp_terms(text, 2, 2)
        self.assertEqual('source', prove.verify(['wanted', '42'], ids, literals))
        with self.assertRaises(ValueError):
            prove.verify(['unrelated'], ids, literals)

    def test_api_proof_requires_only_documented_names_and_no_literals(self):
        api = prove.api_names('API `TView.HandleEvent` and `GetEvent`')
        self.assertEqual('api', prove.verify(['TView', '.', 'HandleEvent'], api=api))
        with self.assertRaises(ValueError):
            prove.verify(['TView', '42'], api=api)
        with self.assertRaises(ValueError):
            prove.verify(['undocumented'], api=api)

    def test_comments_do_not_supply_source_evidence(self):
        ids, literals = prove.cpp_terms('int actual; // forged_name 9\n')
        with self.assertRaises(ValueError):
            prove.verify(['forged_name', '9'], ids, literals)

    def test_allowed_source_must_be_cpp(self):
        allowed = ['/tmp/allowed/source.cpp', '/tmp/allowed/API-NAMES.md']
        self.assertTrue(prove.is_allowed_cpp_source('/tmp/allowed/source.cpp', allowed))
        self.assertFalse(prove.is_allowed_cpp_source('/tmp/allowed/API-NAMES.md', allowed))
        self.assertFalse(prove.is_allowed_cpp_source('/tmp/elsewhere/source.cpp', allowed))

    def known_row(self, tokens):
        digest = prove.window_hash(tokens)
        return ('raw\t%d\t%s\tlib/ref.pas:1\thttps://github.com/example/review\ttest\n'
                % (len(tokens), digest)), digest

    def test_known_entries_require_exact_api_proofs(self):
        with tempfile.TemporaryDirectory() as d:
            known_path = os.path.join(d, 'known.txt')
            proofs_path = os.path.join(d, 'known-proofs.json')
            allowed_path = os.path.join(d, 'allowed.txt')
            api_path = os.path.join(d, 'API-NAMES.md')
            tokens = ['TView', '.', 'HandleEvent']
            row, digest = self.known_row(tokens)
            with open(known_path, 'w', encoding='utf-8') as fh:
                fh.write(row)
            with open(allowed_path, 'w', encoding='utf-8') as fh:
                fh.write('')
            with open(api_path, 'w', encoding='utf-8') as fh:
                fh.write('API `TView.HandleEvent`\n')
            with open(proofs_path, 'w', encoding='utf-8') as fh:
                json.dump([{'comparison': 'raw', 'count': len(tokens), 'window': digest,
                            'reference': 'lib/ref.pas', 'line': 1, 'tokens': tokens, 'api': True}], fh)
            self.assertEqual(1, prove.validate_known(known_path, proofs_path, allowed_path, api_path))

    def test_known_entry_without_proof_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            paths = [os.path.join(d, name) for name in ('known.txt', 'proofs.json', 'allowed.txt', 'API-NAMES.md')]
            row, _ = self.known_row(['TView', '.', 'HandleEvent'])
            with open(paths[0], 'w', encoding='utf-8') as fh:
                fh.write(row)
            with open(paths[1], 'w', encoding='utf-8') as fh:
                fh.write('[]')
            with open(paths[2], 'w', encoding='utf-8') as fh:
                fh.write('')
            with open(paths[3], 'w', encoding='utf-8') as fh:
                fh.write('API `TView.HandleEvent`\n')
            with self.assertRaisesRegex(ValueError, 'without proof'):
                prove.validate_known(*paths)

    def test_known_source_proof_must_be_in_generated_allowlist(self):
        with tempfile.TemporaryDirectory() as d:
            corpus = os.path.join(d, 'corpora')
            os.mkdir(corpus)
            source = os.path.join(corpus, 'source.cpp')
            with open(source, 'w', encoding='utf-8') as fh:
                fh.write('int row = 42;\n')
            allowed_path = os.path.join(corpus, 'allowed.txt')
            with open(allowed_path, 'w', encoding='utf-8') as fh:
                fh.write(source + '\n')
            known_path = os.path.join(d, 'known.txt')
            proofs_path = os.path.join(d, 'proofs.json')
            api_path = os.path.join(d, 'API-NAMES.md')
            tokens = ['row', '42']
            row, digest = self.known_row(tokens)
            with open(known_path, 'w', encoding='utf-8') as fh:
                fh.write(row)
            with open(api_path, 'w', encoding='utf-8') as fh:
                fh.write('')
            proof = {'comparison': 'raw', 'count': len(tokens), 'window': digest,
                     'reference': 'lib/ref.pas', 'line': 1, 'tokens': tokens,
                     'source': {'path': 'source.cpp', 'lines': [1, 1]}}
            with open(proofs_path, 'w', encoding='utf-8') as fh:
                json.dump([proof], fh)
            self.assertEqual(1, prove.validate_known(known_path, proofs_path, allowed_path, api_path))
            proof['source']['path'] = '../known.txt'
            with open(proofs_path, 'w', encoding='utf-8') as fh:
                json.dump([proof], fh)
            with self.assertRaisesRegex(ValueError, 'generated-allowlist'):
                prove.validate_known(known_path, proofs_path, allowed_path, api_path)


if __name__ == '__main__':
    unittest.main()
