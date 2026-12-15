#!/usr/bin/env python3
"""Regression tests for the strict audit profile and repository-wide Markdown coverage."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AUDIT = os.path.join(HERE, 'borrow-audit.py')
VALUES = [1000, 2731, 4096, 513, 777, 9001, 65, 300, 4242, 1234, 5555, 8080]


class StrictProfile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, 'corpus'))
        self.ref = os.path.join(self.root, 'corpus', 'ref.pas')
        self.list = os.path.join(self.root, 'corpus', 'list.txt')
        self.src = os.path.join(self.root, 'src')
        os.makedirs(self.src)
        with open(self.list, 'w') as f: f.write(self.ref + '\n')

    def tearDown(self):
        self.tmp.cleanup()

    def run_audit(self, *args, cwd=None):
        env=dict(os.environ, PYTHONHASHSEED='0')
        return subprocess.run([sys.executable, AUDIT, '--ref', self.list, '--cache', '', *args],
                              capture_output=True, text=True, env=env, cwd=cwd)

    def test_default_raw_threshold_is_strict_16(self):
        source='program p; begin A := B + 1; A := B + 1; end.\n'
        with open(self.ref, 'w') as f: f.write(source)
        with open(os.path.join(self.src, 'same.pas'), 'w') as f: f.write(source)
        r=self.run_audit(self.src)
        self.assertEqual(r.returncode, 1, r.stdout+r.stderr)
        self.assertRegex(r.stdout, r'raw\s+1[6-9]\s')

    def test_default_ren_threshold_is_strict_60(self):
        source='program p; begin A := B + 1; A := B + 1; end.\n'
        with open(self.ref, 'w') as f: f.write(source)
        with open(os.path.join(self.src, 'same.pas'), 'w') as f: f.write(source)
        r=self.run_audit(self.src)
        self.assertIn('ren >= 60', r.stdout)

    def test_markdown_literals_are_checked_in_the_tree(self):
        ref=os.path.join(self.root,'corpus','ref.cpp')
        with open(ref,'w') as f: f.write('static const int x[] = {'+', '.join(map(str,VALUES))+'};\n')
        with open(self.list,'w') as f: f.write(ref+'\n')
        with open(os.path.join(self.src,'README.md'),'w') as f: f.write('Values: '+' '.join(map(str,VALUES))+'\n')
        r=self.run_audit(self.src)
        self.assertEqual(r.returncode, 1, r.stdout+r.stderr)
        self.assertIn('lit',r.stdout)

    def test_markdown_history_is_checked(self):
        ref=os.path.join(self.root,'corpus','ref.cpp')
        with open(ref,'w') as f: f.write('static const int x[] = {'+', '.join(map(str,VALUES))+'};\n')
        with open(self.list,'w') as f: f.write(ref+'\n')
        repo=os.path.join(self.root,'history'); os.makedirs(repo)
        subprocess.run(['git','init','-q',repo],check=True)
        subprocess.run(['git','-C',repo,'config','user.name','test'],check=True)
        subprocess.run(['git','-C',repo,'config','user.email','test@example.invalid'],check=True)
        readme=os.path.join(repo,'README.md')
        with open(readme,'w') as f: f.write('initial documentation\n')
        subprocess.run(['git','-C',repo,'add','README.md'],check=True)
        subprocess.run(['git','-C',repo,'commit','-qm','initial'],check=True)
        base=subprocess.check_output(['git','-C',repo,'rev-parse','HEAD'],text=True).strip()
        with open(readme,'w') as f: f.write('Values: '+' '.join(map(str,VALUES))+'\n')
        subprocess.run(['git','-C',repo,'add','README.md'],check=True)
        subprocess.run(['git','-C',repo,'commit','-qm','document'],check=True)
        r=self.run_audit('--git-range',base+'..HEAD',cwd=repo)
        self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        self.assertIn('lit',r.stdout)


if __name__ == '__main__':
    unittest.main()
