"""Freeze transitive local Python imports for verifier-only snapshots."""

import ast
import keyword
import sys

STDLIB = frozenset(getattr(sys, "stdlib_module_names", ())) | frozenset(
    sys.builtin_module_names
)


def dependencies(directory, contents, reserved, remaining):
    from projects import source

    found = {}
    known = {str(name) for name in contents} | {str(name) for name in reserved}
    queue = [
        (str(name), data)
        for name, data in contents.items()
        if str(name).endswith(".py")
    ]
    probes = 0

    def valid(parts):
        return bool(parts) and all(
            p.isidentifier() and not keyword.iskeyword(p) for p in parts
        )

    def join(base, *tail):
        return "/".join((*base, *tail))

    def probe(name):
        nonlocal probes
        if probes >= 200:
            raise ValueError("Probe budget")
        probes += 1
        path = directory / name
        if path.is_symlink() or (path.exists() and path.resolve() != path):
            raise ValueError("Local import must not use symlinks")
        return path.is_file()

    def add(paths):
        nonlocal remaining
        for name in paths:
            if name in known:
                continue
            if len(known) >= 40:
                return
            data = source(directory, "WORKTREE", name, remaining)
            remaining -= len(data)
            known.add(name)
            found[name] = data
            queue.append((name, data))

    def one(base, part):
        files = [
            (join(base, part + ".py"), False),
            (join(base, part, "__init__.py"), True),
        ]
        hits = [item for item in files if probe(item[0])]
        if len(hits) > 1:
            raise ValueError("Ambiguous local import")
        return hits[0] if hits else None

    def descend(base, parts):
        paths = []
        for index, part in enumerate(parts):
            hit = one(base, part)
            if not hit:
                return paths, None
            paths.append(hit[0])
            base += (part,)
            if index < len(parts) - 1 and not hit[1]:
                return paths, None
        return paths, base if hit[1] else None

    def absolute(parts, importer):
        if not valid(parts) or parts[0] in STDLIB:
            return [], None
        bases = ((), ("src",), tuple(importer.split("/")[:-1]), *extra_bases)
        hits = [
            (p, d) for p, d in (descend(b, parts) for b in dict.fromkeys(bases)) if p
        ]
        if len(hits) > 1:
            raise ValueError("Ambiguous local import")
        if not hits:
            return [], None
        return hits[0]

    def relative(importer, level, parts):
        parent = tuple(importer.split("/")[:-1])
        up = level - 1
        if up >= len(parent):
            raise ValueError("Invalid relative import")
        base = parent[: len(parent) - up] if up else parent
        if not valid(base) or (parts and not valid(parts)):
            raise ValueError("Invalid local import name")
        init = join(base, "__init__.py")
        paths = [init] if probe(init) else []
        if not parts:
            return paths, base
        more, package = descend(base, parts)
        return paths + more, package

    def children(package, names):
        paths = []
        for alias in names:
            if alias.name == "*":
                continue
            if not valid((alias.name,)):
                raise ValueError("Invalid local import name")
            hit = one(package, alias.name)
            if hit:
                paths.append(hit[0])
        return paths

    while queue and len(known) < 40 and probes < 200:
        name, data = queue.pop(0)
        if not valid(name[:-3].split("/")):
            continue
        try:
            tree = ast.parse(data.decode("utf-8"), filename=name)
        except (SyntaxError, ValueError, TypeError, RecursionError, UnicodeDecodeError):
            continue
        extra_bases = []
        for stmt in tree.body:
            call = stmt.value if isinstance(stmt, ast.Expr) else None
            if not isinstance(call, ast.Call) or not call.args:
                continue
            func = call.func
            if not (
                isinstance(func, ast.Attribute)
                and func.attr in ("insert", "append")
                and isinstance(func.value, ast.Attribute)
                and func.value.attr == "path"
                and isinstance(func.value.value, ast.Name)
                and func.value.value.id == "sys"
            ):
                continue
            literal = call.args[-1]
            if isinstance(literal, ast.Constant) and isinstance(literal.value, str):
                parts = tuple(literal.value.split("/"))
                if valid(parts) and len(parts) <= 6 and len(extra_bases) < 4:
                    extra_bases.append(parts)
        for node in ast.walk(tree):
            if len(known) >= 40 or probes >= 200:
                break
            try:
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        add(absolute(alias.name.split("."), name)[0])
                elif (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "import_module"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "importlib"
                    and len(node.args) == 1
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                ):
                    add(absolute(node.args[0].value.split("."), name)[0])
                elif isinstance(node, ast.ImportFrom):
                    parts = node.module.split(".") if node.module else []
                    if node.level:
                        paths, package = relative(name, node.level, parts)
                    elif parts:
                        paths, package = absolute(parts, name)
                    else:
                        continue
                    add(paths)
                    if package is not None:
                        add(children(package, node.names))
            except (ValueError, OSError, RuntimeError):
                # Discovery is optional. Never widen scope on ambiguous paths.
                continue
    return found
