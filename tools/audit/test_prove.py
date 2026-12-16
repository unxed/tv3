import importlib.util
import hashlib
import os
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


if __name__ == '__main__':
    unittest.main()
