import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from staged_slop import MAX_SOURCE_BYTES, scan


class StagedSlopTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'commit.gpgsign', 'false')

    def git(self, *args):
        subprocess.run(['git', *args], cwd=self.root, capture_output=True, check=True)

    def write(self, name, source):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding='utf-8')

    def test_scans_only_newly_staged_lines(self):
        name = 'frontend/src/한 글\t[0].jsx'
        old = 'console.log("old")\nexport const old = 3\n'
        self.write(name, old)
        self.git('add', '.')
        self.git('commit', '-qm', 'baseline')
        self.write(name, old + 'console.log("new"); // temporary\ndebugger;\n')
        self.git('add', '.')
        self.write(name, old + 'export const workingTree = true\n')
        self.assertEqual([(f['path'], f['line'], f['rule']) for f in scan(self.root)],
                         [(name, 3, 'console-log'), (name, 4, 'debugger')])

    def test_ignores_strings_comments_and_non_product_files(self):
        self.write('frontend/src/Example.tsx', '''/*
console.log("inside block comment")
*/
const sample = `example
console.log("inside template")
debugger;
`;
// debugger;
const message = 'console.log(3)';
console.error('keep user-visible error');
''')
        for name in ('frontend/src/Example.test.tsx', 'frontend/src/__tests__/example.js',
                     'node_modules/service.js', 'frontend/vite.config.js', 'frontend/src/style.css'):
            self.write(name, 'debugger;\n')
        self.git('add', '.')
        self.assertEqual(scan(self.root), [])

    def test_generic_js_and_python_debuggers_keep_cli_output_and_strings(self):
        self.write('tools/release.mts', 'console.log("result");\ndebugger;\n')
        self.write('app.py', 'print("breakpoint()")\n# breakpoint()\nbreakpoint()\n')
        self.write('pkg/test_thing.py', 'breakpoint()\n')
        self.write('dist/generated.cjs', 'debugger;\n')
        self.git('add', '.')
        self.assertEqual([(f['path'], f['line'], f['rule']) for f in scan(self.root)],
                         [('app.py', 3, 'python-breakpoint'), ('tools/release.mts', 2, 'debugger')])

    def test_skips_binary_blobs_and_does_not_reflag_existing_breakpoint(self):
        (self.root / 'binary.js').write_bytes(b'\xff\x00\n' + b'debugger;')
        self.write('app.py', 'breakpoint()\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'baseline')
        self.write('app.py', 'breakpoint()\nprint("working")\n')
        (self.root / 'binary.js').write_bytes(b'\xff\x00\ndebugger;\n')
        self.git('add', '.')
        self.assertEqual(scan(self.root), [])

    def test_skips_oversized_files_and_preimages_outside_generated_folders(self):
        large = 'x' * MAX_SOURCE_BYTES + '\n'
        self.write('was-large.js', large)
        self.git('add', '.')
        self.git('commit', '-qm', 'baseline')
        self.write('was-large.js', 'debugger;\n')
        self.write('bundle.js', 'debugger;\n' + large)
        self.write('tables.py', 'breakpoint()\n' + large)
        self.write('service.ts', 'debugger;\n')
        self.git('add', '.')
        self.assertEqual([(f['path'], f['rule']) for f in scan(self.root)], [('service.ts', 'debugger')])

    def test_rename_does_not_reflag_existing_lines(self):
        before, after = 'frontend/src/a.js', 'frontend/src/b.js'
        self.write(before, 'debugger;\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'baseline')
        self.git('mv', before, after)
        self.assertEqual(scan(self.root), [])

    def test_git_failure_propagates(self):
        with TemporaryDirectory() as outside_git, self.assertRaises(subprocess.CalledProcessError):
            scan(Path(outside_git))


if __name__ == '__main__':
    unittest.main()
