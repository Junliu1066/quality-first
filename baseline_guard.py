"""Read-only check. Run a trusted copy outside both immutable test snapshots.

python3 -ISB "$TRUSTED/baseline_guard.py" "$BASE" "$CANDIDATE"
The baseline may itself be the trusted checkout. Never import the candidate.
"""
import argparse
import hashlib
from pathlib import Path
import sys


def regular(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError('not a regular standalone file')
    return path


def inventory(root):
    manifest = regular(root / 'cases.txt')
    if manifest.stat().st_size > 2 * 1024 * 1024:
        raise ValueError('oversized inventory')
    names = manifest.read_text(encoding='utf-8').splitlines()
    if not names or len(names) != len(set(names)) or any(not n or n != n.strip() for n in names):
        raise ValueError('invalid inventory')
    return set(names)


def files(folder):
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError('missing test directory')
    for child in folder.iterdir():
        if child.is_dir():
            yield from files(child)
        else:
            yield regular(child)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def check(base, candidate):
    base, candidate = base.resolve(strict=True), candidate.resolve(strict=True)
    if (base.is_relative_to(candidate) or candidate.is_relative_to(base)
            or Path(__file__).resolve().is_relative_to(candidate)):
        raise ValueError('independent baseline and verifier required')
    if not inventory(base) <= inventory(candidate):
        return False
    protected = {p.relative_to(base): p for p in files(base / 'tests')}
    current = {p.relative_to(candidate): p for p in files(candidate / 'tests')}
    if not protected or not protected.keys() <= current.keys():
        return False
    return all(digest(path) == digest(current[key]) for key, path in protected.items())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    try:
        if check(args.base, args.candidate):
            return 0
        print('Protected test content or inventory changed', file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError):
        print('Incomplete or unsafe test baseline comparison', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
