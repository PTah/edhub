"""Статическая проверка: в функциях нет обращений к необъявленным именам.

Причина: в `App.tick` остались `state` и `cfg` вместо `self.state`/`self.cfg`.
`tick` ловил любое исключение и молча писал его в `error.log` раз в 30 секунд,
поэтому верхний оверлей просто перестал обновляться — ни падения, ни звука.

Такой класс ошибок ловится синтаксическим анализом: имена, которые читаются,
но нигде в функции не присваиваются и не приходят аргументами, — опечатка
(глобальные имена, встроенные функции и модули-импорты исключаем).
"""
from __future__ import annotations

import ast
import builtins
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("EDHUD_LANG", "ru")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# имена, которые в проекте законно приходят «снаружи» функции
_ALLOWED_GLOBALS = {"__file__", "__name__", "__doc__", "__class__", "__debug__"}


def _module_globals(tree: ast.Module) -> set[str]:
    """Имена, которые модуль связывает на верхнем уровне.

    `if`/`try` на уровне модуля тоже связывают имена (например, константы
    `ALL`/`RANGE` в `bio.py` или `SM_CXICON` в `icon.py` создаются внутри
    `if sys.platform == "win32":`), поэтому обходим всё, кроме тел функций.
    """
    names: set[str] = set()

    def visit(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names.add(child.name)
                continue
            if isinstance(child, ast.ClassDef):
                names.add(child.name)
                continue
            if isinstance(child, (ast.Import, ast.ImportFrom)):
                for alias in child.names:
                    names.add((alias.asname or alias.name).split(".")[0])
                continue
            if isinstance(child, ast.Assign):
                for target in child.targets:
                    names.update(_target_names(target))
            elif isinstance(child, (ast.AnnAssign, ast.AugAssign)):
                names.update(_target_names(child.target))
            visit(child)

    visit(tree)
    return names


def _own_nodes(fn: ast.AST):
    """Обойти тело функции, не заходя во вложенные функции и классы."""
    for child in ast.iter_child_nodes(fn):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            # сама вложенная функция связывает только своё имя
            yield child
            continue
        yield child
        yield from _own_nodes(child)


def _target_names(target: ast.AST) -> set[str]:
    """Имена из цели присваивания: `x`, `x, y = …`, `[a, b]`, `x: int`."""
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        names: set[str] = set()
        for element in target.elts:
            names |= _target_names(element)
        return names
    if isinstance(target, ast.Starred):
        return _target_names(target.value)
    return set()


def _bound_in(node: ast.AST) -> set[str]:
    """Имена, которые функция связывает сама: аргументы, присваивания, for, with…"""
    bound: set[str] = set()
    for sub in _own_nodes(node):
        if isinstance(sub, ast.arg):
            bound.add(sub.arg)
        elif isinstance(sub, ast.Name) and isinstance(sub.ctx, (ast.Store, ast.Del)):
            bound.add(sub.id)
        elif isinstance(sub, ast.ExceptHandler) and sub.name:
            bound.add(sub.name)
        elif isinstance(sub, (ast.Global, ast.Nonlocal)):
            bound.update(sub.names)
        elif isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(sub.name)
        elif isinstance(sub, (ast.Import, ast.ImportFrom)):
            for alias in sub.names:
                bound.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(sub, ast.Assign):
            for target in sub.targets:
                bound |= _target_names(target)
        elif isinstance(sub, (ast.AnnAssign, ast.AugAssign)):
            bound |= _target_names(sub.target)
    return bound


def _free_names(fn: ast.AST) -> set[str]:
    loads = {
        sub.id
        for sub in _own_nodes(fn)
        if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load)
    }
    return loads - _bound_in(fn)


def _functions_with_parents(tree: ast.AST):
    """Все функции модуля вместе с признаком «вложена в другую функцию».

    Вложенной функции законно доступны имена объемлющей (`self`, замыкания),
    поэтому такие мы не проверяем — иначе одни ложные срабатывания.
    """
    def walk(node: ast.AST, nested: bool):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield child, nested
                yield from walk(child, True)
                continue
            if isinstance(child, ast.ClassDef):
                # метод класса: `self` приходит аргументом, но вложенные в метод
                # функции уже пользуются замыканием
                yield from walk(child, nested)
                continue
            yield from walk(child, nested)

    yield from walk(tree, False)


def module_files() -> list[Path]:
    files = sorted((ROOT / "edhud").glob("*.py"))
    files += sorted((ROOT / "tools").glob("*.py"))
    files.append(ROOT / "run.py")
    return [path for path in files if path.is_file()]


class UndefinedNameTests(unittest.TestCase):
    def test_no_undefined_names_in_functions(self) -> None:
        builtin_names = set(dir(builtins))
        problems: list[str] = []
        for path in module_files():
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (OSError, SyntaxError) as exc:
                problems.append(f"{path.name}: не разобран ({exc})")
                continue
            globals_here = _module_globals(tree) | builtin_names | _ALLOWED_GLOBALS
            for node, nested in _functions_with_parents(tree):
                if nested:
                    continue
                free = _free_names(node) - globals_here
                for name in sorted(free):
                    problems.append(
                        f"{path.name}:{node.lineno} {node.name}() — неизвестное имя «{name}»"
                    )
        self.assertEqual(problems, [], "\n".join(problems))

    def _build_view_calls(self, tree: ast.AST, function_name: str) -> list[ast.Call]:
        func = None
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == function_name:
                func = node
                break
        self.assertIsNotNone(func, f"в App пропала функция {function_name}()")
        return [
            sub
            for sub in ast.walk(func)
            if isinstance(sub, ast.Call)
            and isinstance(sub.func, ast.Attribute)
            and sub.func.attr == "build_view"
        ]

    def test_tick_builds_view_from_self_state(self) -> None:
        """Главный регресс: вид собирается из self.state/self.cfg.

        Отрисовка HUD вынесена в `_paint_overlay`, чтобы её ошибка не мешала
        обновлять окно и вкладки.
        """
        source = (ROOT / "edhud" / "app.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        calls = self._build_view_calls(tree, "_paint_overlay")
        self.assertTrue(calls, "_paint_overlay() больше не обновляет оверлей")
        for call in calls:
            first = ast.unparse(call.args[0])
            second = ast.unparse(call.args[1])
            self.assertEqual(first, "self.state", f"build_view получил {first!r} вместо self.state")
            self.assertEqual(second, "self.cfg", f"build_view получил {second!r} вместо self.cfg")

    def test_tick_paints_overlay_and_window_separately(self) -> None:
        """Кадр обязан обновлять HUD и окно независимо, каждый в своём try."""
        source = (ROOT / "edhud" / "app.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        tick = None
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "tick":
                tick = node
                break
        self.assertIsNotNone(tick, "в App пропал tick()")
        called = {
            sub.func.attr
            for sub in ast.walk(tick)
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute)
        }
        self.assertIn("_paint_overlay", called, "tick() не рисует верхний HUD")
        self.assertIn("_paint_window", called, "tick() не обновляет окно Summary")
        # и обе части обёрнуты в собственный try
        for name in ("_paint_overlay", "_paint_window"):
            calls = self._build_view_calls(tree, name) if name == "_paint_overlay" else None
            del calls
            func = next(
                node
                for node in ast.walk(tree)
                if isinstance(node, ast.FunctionDef) and node.name == name
            )
            handlers = [n for n in ast.walk(func) if isinstance(n, ast.Try) and n.handlers]
            self.assertTrue(handlers, f"{name}() не ловит свои ошибки отдельно")

    def test_tick_error_is_logged_not_swallowed_silently(self) -> None:
        """Ошибка кадра обязана попасть в лог сессии, а не потеряться.

        Раньше она уходила в отдельный error.log; с 1.17 у каждой сессии свой
        файл (имя — дата и время старта), и всё пишется туда же. Проверяем
        суть, а не имя файла: вызов записи в `_note_tick_error` есть, и он
        идёт через лог сессии.
        """
        source = (ROOT / "edhud" / "app.py").read_text(encoding="utf-8")
        self.assertIn("def _note_tick_error", source)
        start = source.index("def _note_tick_error")
        end = source.find("\n    def ", start + 10)
        body = source[start:end if end > 0 else len(source)]
        self.assertIn("self.log.info", body, "ошибка кадра не пишется в лог сессии")
        self.assertIn("traceback.format_exc", body)


if __name__ == "__main__":
    unittest.main()
