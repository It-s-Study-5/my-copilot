"""Find newly staged debug statements in project source files."""

import ast
import os
from pathlib import Path, PurePosixPath
import re
import subprocess


MAX_SOURCE_BYTES = 512 * 1024


# Mask complete comments and literals before inspecting individual source lines.
# A literal becomes a placeholder so it cannot join tokens on either side.
_NON_CODE = re.compile(
    r"//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)|"
    r'''"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|`(?:\\[\s\S]|[^`\\])*`'''
)
_RULES = (
    (re.compile(r"console\s*\.\s*log\s*\([^;]*\)\s*;?"), 'console-log',
     '브라우저 코드에 디버그 출력이 추가됐습니다. 배포 전에 이 로그를 정리하세요.'),
    (re.compile(r'debugger\s*;?'), 'debugger',
     '디버거가 연결되면 이 줄에서 실행이 멈출 수 있습니다.'),
)
_HUNK = re.compile(rb'^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@', re.MULTILINE)


def _git(root, *args):
    return subprocess.run(['git', *args], cwd=root, capture_output=True, check=True).stdout


def debug_source(name):
    path = PurePosixPath(name)
    excluded = {'test', 'tests', '__tests__', '__mocks__', 'fixtures', 'node_modules',
                'vendor', 'build', 'dist', 'coverage', 'venv', 'site-packages', '__pycache__'}
    return (
        path.suffix.lower() in {'.js', '.jsx', '.ts', '.tsx', '.mjs', '.cjs', '.mts', '.cts', '.py'}
        and not any(part.startswith('.') or part.lower() in excluded for part in path.parts)
        and not {'test', 'spec', 'stories', 'config', 'min', 'generated'}.intersection(path.name.lower().split('.')[:-1])
        and not (path.suffix == '.py' and (path.name.startswith('test_') or path.name.endswith('_test.py')))
    )


def _added_lines(root, old_oid, new_oid, line_count):
    if not old_oid.strip(b'0'):
        return range(1, line_count + 1)
    patch = _git(root, 'diff', '--no-ext-diff', '--no-textconv', '--no-color',
                 '--inter-hunk-context=0', '--unified=0', old_oid, new_oid)
    lines = set()
    for match in _HUNK.finditer(patch):
        start = int(match[1])
        count = int(match[2] or b'1')
        lines.update(range(start, start + count))
    return lines


def _mask(match):
    token = match[0]
    marker = ' ' if token.startswith('/') else '0'
    return marker + '\n' * token.count('\n')


def _statements(name, source, added):
    if name.lower().endswith('.py'):
        if b'breakpoint' not in source:
            return
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError):
            return
        for node in ast.walk(tree):
            if isinstance(node, ast.Expr) and node.lineno in added and isinstance(node.value, ast.Call):
                call = node.value
                if isinstance(call.func, ast.Name) and call.func.id == 'breakpoint' and not (call.args or call.keywords):
                    yield node.lineno, 'python-breakpoint', 'breakpoint() 호출이 추가됐습니다.'
        return

    try:
        lines = _NON_CODE.sub(_mask, source.decode('utf-8-sig')).split('\n')
    except UnicodeDecodeError:
        return
    # A console.log may be intentional CLI output. Keep this policy scoped to
    # the existing browser tree; debugger is meaningful in any JS/TS module.
    browser = PurePosixPath(name).parts[:2] == ('frontend', 'src')
    for number in added:
        line = lines[number - 1]
        for pattern, rule, message in _RULES:
            if (browser or rule != 'console-log') and pattern.fullmatch(line.strip()):
                yield number, rule, message


def scan(root: Path) -> list[dict]:
    raw = _git(root, 'diff', '--cached', '--raw', '--no-abbrev', '--find-renames',
               '--diff-filter=AMRT', '-z', '--')
    fields = iter(raw.split(b'\0')[:-1])
    findings = []
    for header in fields:
        old_mode, mode, old_oid, new_oid, status = header.split()
        old_mode = old_mode.lstrip(b':')
        name = os.fsdecode(next(fields))
        if status.startswith(b'R'):
            name = os.fsdecode(next(fields))
        if mode not in (b'100644', b'100755') or not debug_source(name) or old_oid == new_oid:
            continue
        # Git's patch needs both blobs. Reject large inputs before loading either.
        if int(_git(root, 'cat-file', '-s', new_oid)) > MAX_SOURCE_BYTES:
            continue
        if old_mode not in (b'100644', b'100755'):
            old_oid = b'0'
        elif int(_git(root, 'cat-file', '-s', old_oid)) > MAX_SOURCE_BYTES:
            continue
        source = _git(root, 'cat-file', 'blob', new_oid)
        if b'\0' in source:
            continue
        added = _added_lines(root, old_oid, new_oid, source.count(b'\n') + 1)
        for number, rule, message in sorted(_statements(name, source, added)):
            findings.append(dict(path=name, line=number, rule=rule, message=message))
    return findings
