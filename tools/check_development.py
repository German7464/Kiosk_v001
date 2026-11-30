"""Select existing source checks or collect a read-only Windows lab preflight."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

from tools import development_lab


ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def source_identity():
    paths = git('ls-files', '-coz', '--exclude-standard', '--', 'kiosk', 'tests', 'tools',
                'contracts', 'run.py', 'requirements*.txt', 'pyproject.toml')
    digest = hashlib.sha256()
    for name in sorted(set(paths.decode().split('\0')) - {''}):
        path = ROOT / name
        content = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else 'missing'
        digest.update(f'{name}\0{content}\n'.encode())
    return {'head': git('rev-parse', 'HEAD').decode().strip(), 'source_sha256': digest.hexdigest()}


def source(args, report, folder):
    commands = []
    if args.unittest:
        commands.append([sys.executable, '-m', 'unittest', '-v', *args.unittest])
    commands.extend(['node', test] for test in args.node)
    before = source_identity()
    report.update(scope='selected source tests', source=before)
    for number, command in enumerate(commands, 1):
        path = folder / f'{number:02d}.log'
        print(subprocess.list2cmdline(command), flush=True)
        start = time.perf_counter()
        with path.open('wb') as log:
            try:
                run = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
                status = 'PASS' if run.returncode == 0 else 'FAIL'
                exit_code = run.returncode
            except OSError as exc:
                log.write(str(exc).encode())
                status, exit_code = 'BLOCKED', None
        check = dict(command=command, status=status, exit_code=exit_code,
                     seconds=round(time.perf_counter() - start, 3), log=path.name)
        if command[0] == sys.executable:
            output = path.read_text(encoding='utf-8', errors='replace')
            summary = re.findall(r'^Ran (\d+) tests? in .*$', output, re.MULTILINE)
            if summary:
                check['unittest_reported'] = int(summary[-1])
            skips = re.findall(r'^(.+?) \.\.\. skipped (.+)$', output, re.MULTILINE)
            if skips:
                check['skipped'] = [dict(test=test, reason=reason) for test, reason in skips]
        report['checks'].append(check)
    if source_identity() != before:
        report['checks'].append(dict(status='FAIL', reason='source_changed_during_checks'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, required=True, help='New local results directory')
    modes = parser.add_subparsers(dest='mode', required=True)
    quick = modes.add_parser('source')
    quick.add_argument('--unittest', nargs='+', default=[], metavar='MODULE[.CLASS[.METHOD]]')
    quick.add_argument('--node', nargs='+', default=[], metavar='tests/test_NAME.js')
    lab = modes.add_parser('lab')
    lab.add_argument('inventory', type=Path)
    lab.add_argument('--ticket', type=Path, help='Optional private JSON with issued/expires')
    pairing = modes.add_parser('wait-request')
    pairing.add_argument('inventory', type=Path)
    pairing.add_argument('file', type=Path)
    pairing.add_argument('--issued-after', type=int, required=True, help='UTC epoch at start of capture')
    args = parser.parse_args()
    if args.mode == 'source':
        if not (args.unittest or args.node):
            parser.error('Select named unittest or Node tests.')
        if any(not re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*', name) for name in args.unittest):
            parser.error('Use qualified unittest names.')
        if any(not re.fullmatch(r'tests/test_[a-z_]+\.js', name) or not (ROOT / name).is_file()
               for name in args.node):
            parser.error('Select existing tests/test_*.js files.')
    args.results.mkdir(parents=True, exist_ok=False)
    report = dict(run_id=str(uuid.uuid4()), timestamp_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                  mode=args.mode, checks=[], artifacts=[], qualification='NOT RUN')
    start = time.perf_counter()
    try:
        if args.mode == 'source':
            source(args, report, args.results)
        else:
            inventory = development_lab.read_json(args.inventory, 32768)
            report['inventory_sha256'] = hashlib.sha256(json.dumps(inventory, sort_keys=True).encode()).hexdigest()
            if args.mode == 'lab':
                report.update(development_lab.inspect(inventory, args.ticket))
            else:
                report.update(development_lab.wait_request(inventory, args.file, args.issued_after))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        detail = str(exc) if args.mode == 'source' or isinstance(exc, development_lab.InputError) else type(exc).__name__
        report['checks'].append(dict(status='BLOCKED', reason='invalid_or_unreadable_input', detail=detail))
    statuses = {check['status'] for check in report['checks']}
    report.update(status='FAIL' if 'FAIL' in statuses else 'BLOCKED' if 'BLOCKED' in statuses else 'PASS',
                  seconds=round(time.perf_counter() - start, 3))
    path = args.results / 'results.json'
    path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(f'{report["status"]} | {report["seconds"]:.3f}s | {path}')
    if args.mode != 'source':
        for check in report['checks']:
            if check['status'] != 'PASS':
                print(f'{check["status"]} {check.get("target", "")} {check["reason"]}'.rstrip())
    return {'PASS': 0, 'FAIL': 1, 'BLOCKED': 2}[report['status']]


if __name__ == '__main__':
    sys.exit(main())
