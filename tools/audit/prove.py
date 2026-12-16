#!/usr/bin/env python3
"""Mechanically validate a provenance proof for one audit window.

Proofs are deliberately narrow: every Pascal identifier and literal in the
reported window must occur in the cited, allowed C++ source lines.  The only
alternative is an API proof, where every identifier is a documented API name
and the window contains no literals.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys


HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location('borrow_audit', os.path.join(HERE, 'borrow-audit.py'))
audit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit)


def pascal_terms(tokens):
    """Return (identifiers, literal values); reject opaque audit sentinels."""
    identifiers, literals = set(), set()
    for token in tokens:
        if isinstance(token, tuple) or token.startswith('\x00'):
            raise ValueError('opaque audit token cannot be proved')
        if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', token):
            if token.lower() not in audit.KEYWORDS:
                identifiers.add(token.lower())
            continue
        matches = list(audit.TOK.finditer(token))
        if len(matches) == 1 and matches[0].group(0) == token:
            kind = matches[0].lastgroup
            if kind in ('str', 'num'):
                literals.add(audit.pas_literal(kind, token))
    return identifiers, literals


def cpp_terms(text, first_line=1, last_line=None):
    """Return identifiers and normalized literal values from a C++ line range."""
    stripped = audit.strip_c(text)
    line_of = audit.lines_of(stripped)
    identifiers, literals = set(), set()
    for match in audit.CTOK.finditer(stripped):
        line = line_of(match.start())
        if line < first_line or (last_line is not None and line > last_line):
            continue
        kind, value = match.lastgroup, match.group(match.lastgroup)
        if kind == 'id':
            identifiers.add(value.lower())
        elif kind in ('str', 'chr', 'num'):
            literals.add(audit.c_literal('num' if kind == 'num' else 'str', value))
    return identifiers, literals


def api_names(text):
    """API names are the identifiers explicitly presented as inline code."""
    names = set()
    for code in re.findall(r'`([^`]+)`', text):
        names.update(word.lower() for word in re.findall(r'[A-Za-z_][A-Za-z0-9_]*', code))
    return names


def is_allowed_cpp_source(path, allowed_paths):
    """Reject documents and files outside the generated C++ source allowlist."""
    return (path.lower().endswith(audit.CPP)
            and os.path.realpath(path) in {os.path.realpath(p) for p in allowed_paths})


def verify(tokens, source_ids=(), source_literals=(), api=()):
    """Raise ValueError unless a source or API proof covers the whole window."""
    identifiers, literals = pascal_terms(tokens)
    missing_ids = identifiers - set(source_ids)
    missing_literals = literals - set(source_literals)
    if not missing_ids and not missing_literals:
        return 'source'
    if not literals and identifiers <= set(api):
        return 'api'
    raise ValueError('unproved identifiers=%s literals=%s' % (
        ','.join(sorted(missing_ids)) or '-', ','.join(sorted(missing_literals)) or '-'))


def window_hash(tokens):
    """Return the borrow-audit SHA-256 for an explicitly supplied token window."""
    return hashlib.sha256(repr(tuple(tokens)).encode()).hexdigest()


def known_key(row):
    """Parse one strict known.txt row into the key used by borrow-audit."""
    match = audit.KNOWN_LINE.fullmatch(row.rstrip('\n'))
    if not match:
        raise ValueError('malformed known.txt row')
    return (match.group(1), int(match.group(2)), match.group(3),
            match.group(4), int(match.group(5)))


def read_known(path):
    rows = {}
    with open(path, encoding='utf-8') as fh:
        for number, row in enumerate(fh, 1):
            if not row.strip() or row.startswith('#'):
                continue
            try:
                key = known_key(row)
            except ValueError as exc:
                raise ValueError('%s:%d: %s' % (path, number, exc))
            if key in rows:
                raise ValueError('%s:%d: duplicate known match' % (path, number))
            rows[key] = True
    return rows


def validate_known(known_path, proofs_path, allowed_path, api_path):
    """Require an exact, mechanically checked proof for every known audit match."""
    known = read_known(known_path)
    with open(proofs_path, encoding='utf-8') as fh:
        proofs = json.load(fh)
    if not isinstance(proofs, list):
        raise ValueError('proof manifest must be a JSON array')
    with open(allowed_path, encoding='utf-8') as fh:
        allowed = [line.strip() for line in fh if line.strip()]
    with open(api_path, encoding='utf-8') as fh:
        api = api_names(fh.read())

    seen = set()
    root = os.path.realpath(os.path.dirname(allowed_path))
    for item in proofs:
        if not isinstance(item, dict):
            raise ValueError('each proof must be a JSON object')
        key = (item.get('comparison'), item.get('count'), item.get('window'),
               item.get('reference'), item.get('line'))
        if key not in known:
            raise ValueError('proof has no exact known.txt entry: %r' % (key,))
        if key in seen:
            raise ValueError('duplicate proof for known.txt entry: %r' % (key,))
        seen.add(key)
        tokens = item.get('tokens')
        if not isinstance(tokens, list) or not all(isinstance(token, str) for token in tokens):
            raise ValueError('proof tokens must be an array of strings')
        if len(tokens) != key[1] or window_hash(tokens) != key[2]:
            raise ValueError('proof tokens do not match known audit window: %r' % (key,))
        source_proof = item.get('source')
        api_proof = item.get('api') is True
        if bool(source_proof) == api_proof:
            raise ValueError('proof must name exactly one of source or api')
        ids, literals = set(), set()
        if source_proof:
            if not isinstance(source_proof, dict) or not isinstance(source_proof.get('path'), str):
                raise ValueError('source proof needs a relative path')
            relpath = source_proof['path']
            if os.path.isabs(relpath):
                raise ValueError('source proof path must be relative to generated corpora')
            source = os.path.realpath(os.path.join(root, relpath))
            if os.path.commonpath((root, source)) != root or not is_allowed_cpp_source(source, allowed):
                raise ValueError('source proof must name a generated-allowlist C++ source')
            lines = source_proof.get('lines')
            if not isinstance(lines, list) or len(lines) != 2 or not all(type(n) is int and n > 0 for n in lines):
                raise ValueError('source proof lines must be [start, end]')
            if lines[0] > lines[1]:
                raise ValueError('source proof line range is reversed')
            with open(source, encoding='latin-1') as src:
                ids, literals = cpp_terms(src.read(), lines[0], lines[1])
        result = verify(tokens, ids, literals, api if api_proof else ())
        if api_proof and result != 'api':
            raise ValueError('API proof was unexpectedly accepted as a source proof')
    missing = set(known) - seen
    if missing:
        raise ValueError('known.txt entries without proof: %d' % len(missing))
    return len(seen)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--window', help='space-separated tokens from the audit window')
    parser.add_argument('--expected-window', help='expected audit window SHA-256; rejects a mismatched citation')
    parser.add_argument('--source', help='allowed C++ source file to inspect')
    parser.add_argument('--allowed-list', help='the exact allowlist generated by fetch-corpora.sh')
    parser.add_argument('--lines', help='inclusive line range in --source, START-END')
    parser.add_argument('--api', help='API-NAMES.md for the API-only proof alternative')
    parser.add_argument('--validate-known', action='store_true', help='validate the proof manifest for every known match')
    parser.add_argument('--known', help='known.txt used by borrow-audit.py')
    parser.add_argument('--proofs', help='JSON proof manifest for known.txt')
    args = parser.parse_args()
    try:
        if args.validate_known:
            if not all((args.known, args.proofs, args.allowed_list, args.api)):
                raise ValueError('--validate-known requires --known, --proofs, --allowed-list, and --api')
            count = validate_known(args.known, args.proofs, args.allowed_list, args.api)
            print('PROVED: %d known audit matches' % count)
            return 0
        if not args.window:
            raise ValueError('--window is required unless --validate-known is used')
        ids, literals = set(), set()
        if args.source:
            if not args.allowed_list:
                raise ValueError('--source requires --allowed-list')
            with open(args.allowed_list, encoding='utf-8') as allow_file:
                allowed = [line.strip() for line in allow_file if line.strip()]
            if not is_allowed_cpp_source(args.source, allowed):
                raise ValueError('--source must be a generated-allowlist C++ source file')
            start, end = (1, None) if not args.lines else tuple(map(int, args.lines.split('-', 1)))
            with open(args.source, encoding='latin-1') as source:
                ids, literals = cpp_terms(source.read(), start, end)
        api = set()
        if args.api:
            with open(args.api, encoding='utf-8') as doc:
                api = api_names(doc.read())
        tokens = args.window.split()
        if args.expected_window and window_hash(tokens) != args.expected_window.lower():
            raise ValueError('audit window SHA-256 does not match --expected-window')
        result = verify(tokens, ids, literals, api)
    except (OSError, ValueError) as exc:
        print('NOT PROVED: %s' % exc, file=sys.stderr)
        return 1
    print('PROVED: %s' % result)
    return 0


if __name__ == '__main__':
    sys.exit(main())
