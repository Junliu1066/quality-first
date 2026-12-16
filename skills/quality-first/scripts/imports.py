"""Extract static imports from a flat Python source directory without running it."""
import ast
import keyword
from pathlib import Path
import sys


DYNAMIC = {'__import__', '__builtins__', 'import_module', 'exec', 'eval',
           'run_module', 'run_path', 'load_module', 'exec_module'}


def _imports(path):
    tree = ast.parse(path.read_bytes(), filename=str(path))
    # Parsing alone accepts invalid scopes such as a module-level return.
    compile(tree, str(path), 'exec', dont_inherit=True)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level or any(alias.name in DYNAMIC or alias.name == '*'
                                 for alias in node.names):
                raise ValueError(f'{path}:{node.lineno}: unsupported import')
            yield node.module
        elif (isinstance(node, ast.Name) and node.id in DYNAMIC or
              isinstance(node, ast.Attribute) and node.attr in DYNAMIC or
              isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
              and node.func.id == 'getattr'):
            raise ValueError(f'{path}:{node.lineno}: dynamic lookup')


def extract(root: Path) -> dict[str, list[str]]:
    """Return sorted local edges, rejecting ambiguous or unsupported input."""
    try:
        if root.is_symlink() or not root.is_dir():
            raise ValueError(f'not a source directory: {root}')
        files = {}
        for path in sorted(root.iterdir()):
            name = path.stem
            if (path.is_symlink() or not path.is_file() or path.suffix != '.py'
                    or not name.isascii() or not name.isidentifier() or keyword.iskeyword(name)
                    or name == '__init__' or name in sys.stdlib_module_names):
                raise ValueError(f'unsupported source entry: {path}')
            files[name] = path
        if not files:
            raise ValueError('empty source directory')

        graph = {}
        for name, path in files.items():
            deps = set(_imports(path)) - sys.stdlib_module_names
            unknown = deps - files.keys()
            if unknown:
                raise ValueError(f'{path}: unsupported imports: {sorted(unknown)}')
            graph[name] = sorted(deps)
        return graph
    except (OSError, SyntaxError, RecursionError, OverflowError) as exc:
        raise ValueError(f'cannot analyze {root}: {exc}') from exc
