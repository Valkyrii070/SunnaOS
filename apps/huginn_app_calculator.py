"""Calculator (apps/qml/Calculator.qml): the sums, the units and the history.

It never imports huginn_app.
"""
import os
import re
import sys
from pathlib import Path

from PySide6.QtCore import Property, QLocale, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication


class Calculator(QObject):
    """Exact decimal arithmetic (no 0.1 + 0.2 surprises). Understands + − × ÷, brackets, % and powers; and, worked out
    as ordinary floating-point numbers, roots, logarithms, trigonometry (degrees or radians), factorials, π and e.
    Finished sums are kept (the last 50) between openings."""
    changed = Signal()
    failed = Signal(str)
    _deliver_failed = Signal(str)
    FUNCS = ("sqrt", "sin", "cos", "tan", "asin", "acos", "atan", "ln", "log", "abs", "fact")

    def __init__(self, demo: bool = False):
        super().__init__()
        self._demo = demo
        self._file = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "huginn" / "calculator.json"
        self._history, self._degrees = [], True
        self._problem, self._load_blocked, self._loaded_ok = "", False, False
        self._deliver_failed.connect(self._on_deliver_failed)
        self._later = None
        if demo:
            self._history = [{"sum": "1,250 × 12", "result": "15,000"}, {"sum": "√(3^2 + 4^2)", "result": "5"}]
        else:
            self._load_state()
            import huginn_store
            self._later = huginn_store.Later(
                self._file, mode=None, default=lambda: {"history": [], "degrees": True},
                damaged=self._on_damaged, failed=self._on_save_error,
            )

    def _on_deliver_failed(self, msg: str) -> None:
        self._problem = msg
        self.failed.emit(msg)
        self.changed.emit()

    def _report(self, msg: str, *, defer: bool = False) -> None:
        self._problem = msg
        print(f"calculator: {msg}", file=sys.stderr)
        if defer:
            QTimer.singleShot(0, lambda m=msg: self.failed.emit(m))
        else:
            self._deliver_failed.emit(msg)

    def _load_state(self) -> None:
        import huginn_store
        try:
            kept = huginn_store.read_json(self._file, None, kind=dict)
        except huginn_store.Damaged as err:
            where = f"; it was kept as {Path(err.kept).name}." if err.kept else "."
            self._report(f"Calculator history couldn't be read{where}", defer=True)
            self._load_blocked = not bool(err.kept)
            return
        except OSError as err:
            self._report(f"Calculator history couldn't be read: {err.strerror or err}.", defer=True)
            self._load_blocked = True
            return
        if kept is None:
            self._loaded_ok = True
            return
        raw_hist = kept.get("history", [])
        if not isinstance(raw_hist, list):
            kept_path = huginn_store.set_aside(self._file)
            where = f"; it was kept as {Path(kept_path).name}." if kept_path else "."
            self._report(f"Calculator history couldn't be read{where}", defer=True)
            self._load_blocked = not bool(kept_path)
            return
        self._history = [h for h in raw_hist if isinstance(h, dict) and "sum" in h and "result" in h][:50]
        self._degrees = bool(kept.get("degrees", True))
        self._loaded_ok = True

    def _on_damaged(self, err):
        where = f"; it was kept as {Path(err.kept).name}." if getattr(err, "kept", "") else "."
        self._report(f"Calculator history couldn't be read{where}")
        if not getattr(err, "kept", "") or not self._loaded_ok:
            raise err
        return {"history": list(self._history), "degrees": self._degrees}

    def _on_save_error(self, err) -> None:
        self._report(f"Couldn't save calculator history: {err}")

    history = Property("QVariantList", lambda self: self._history, notify=changed)
    degrees = Property(bool, lambda self: self._degrees, notify=changed)
    problem = Property(str, lambda self: self._problem, notify=changed)

    def _keep(self, edit=None) -> None:
        if self._demo or self._later is None:
            return
        if self._load_blocked:
            self._report(self._problem or "Couldn't save calculator history: the existing file couldn't be read.")
            return
        if edit is None:
            snap_hist, snap_deg = list(self._history), self._degrees

            def edit(d):
                d.update({"history": snap_hist, "degrees": snap_deg})
        self._later.change(edit)

    @staticmethod
    def _spell(text: str) -> str:
        """The sum as typed, as an expression Python's parser reads: 2π → 2*(pi), √9 → sqrt(9), 5! → fact(5), ^ → **."""
        text = text.replace("×", "*").replace("÷", "/").replace("−", "-").replace("^", "**").replace("π", "(pi)")
        # the decimal mark people write here: 1,5 where a comma is one (it was taken for thousands: ten times out)
        if QLocale().decimalPoint() == ",":
            text = re.sub(r"(?<=\d)\.(?=\d{3}\b)", "", text).replace(",", ".")
        else:
            text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
        text = re.sub(r"√\s*(\d+(?:\.\d+)?|\(pi\))", r"sqrt(\1)", text).replace("√", "sqrt")
        for _ in range(8):                                   # 5! and (2+3)! (innermost brackets first)
            new = re.sub(r"(\d+(?:\.\d+)?|(?:[a-z]+)?\((?:[^()]|\([^()]*\))*\))!", r"fact(\1)", text)
            if new == text:
                break
            text = new
        # a percent added or taken away is of what it's added to, as on any calculator: 50 + 10% is 55, not 50.1
        text = re.sub(r"(\d+(?:\.\d+)?|\([^()]*\))\s*([+-])\s*(\d+(?:\.\d+)?)\s*%", r"\1\2(\1)*\3/100", text)
        text = text.replace("%", "/100")
        # a number or a closing bracket straight before a name or an opening bracket multiplies: 2(3+4), 2sin(30), (1+2)(3+4)
        text = re.sub(r"(\d|\))\s*(?=[a-z(])", r"\1*", text)
        return re.sub(r"\b(%s)\*\(" % "|".join(Calculator.FUNCS), r"\1(", text)

    @staticmethod
    def _eval(text: str, degrees: bool = True):
        import ast
        import math
        from decimal import Decimal, DivisionByZero, InvalidOperation, Overflow, getcontext
        getcontext().prec = 28
        if not text.strip() or len(text) > 200:
            raise ValueError("empty")
        text = Calculator._spell(text)

        def real(x: float):
            if x != x or x in (float("inf"), float("-inf")):
                raise ValueError("bad")
            return Decimal(repr(round(x, 12))).normalize() if abs(x) < 1e15 else Decimal(repr(x))

        def call(name, v):
            x = float(v)
            if name == "abs":
                return abs(v)
            if name == "fact":
                if v != v.to_integral_value() or v < 0 or v > 170:
                    raise ValueError("bad")
                return Decimal(math.factorial(int(v)))
            if name == "sqrt":
                if v < 0:
                    raise ValueError("bad")
                return v.sqrt()
            if name in ("sin", "cos", "tan"):
                r = math.radians(x) if degrees else x
                if name == "tan" and abs(math.cos(r)) < 1e-12:
                    raise ValueError("bad")
                return real(getattr(math, name)(r))
            if name in ("asin", "acos", "atan"):
                r = getattr(math, name)(x)
                return real(math.degrees(r) if degrees else r)
            if name == "ln":
                return real(math.log(x))
            return real(math.log10(x))

        def walk(node):
            if isinstance(node, ast.Expression):
                return walk(node.body)
            if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return Decimal(str(node.value))
            if isinstance(node, ast.Name) and node.id in ("pi", "e"):
                return Decimal(repr(math.pi if node.id == "pi" else math.e))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in Calculator.FUNCS and len(node.args) == 1 and not node.keywords:
                return call(node.func.id, walk(node.args[0]))
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
                value = walk(node.operand)
                return -value if isinstance(node.op, ast.USub) else value
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
                a, b = walk(node.left), walk(node.right)
                if abs(b) > 10000 or (b == b.to_integral_value() and abs(a) > 1 and abs(b) * max(1, abs(a).adjusted()) > 4000):
                    raise ValueError("bad")                  # (too big to be worth working out)
                if b == b.to_integral_value():
                    return a ** int(b)
                if a < 0:
                    raise ValueError("bad")
                return real(float(a) ** float(b))
            if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
                a, b = walk(node.left), walk(node.right)
                return a + b if isinstance(node.op, ast.Add) else a - b if isinstance(node.op, ast.Sub) else a * b if isinstance(node.op, ast.Mult) else a / b
            raise ValueError("unsupported")
        try:
            return walk(ast.parse(text, mode="eval"))
        except (DivisionByZero, ZeroDivisionError):
            raise ZeroDivisionError
        except (SyntaxError, InvalidOperation, Overflow, OverflowError, RecursionError, MemoryError):
            raise ValueError("bad")

    @staticmethod
    def _show(value) -> str:
        from decimal import Decimal
        if value == value.to_integral_value() and abs(value) < Decimal("1e15"):
            return f"{int(value):,}"
        if abs(value) >= Decimal("1e15") or (value != 0 and abs(value) < Decimal("1e-9")):
            return f"{value:.8E}"
        text = f"{value:,.10f}".rstrip("0").rstrip(".")
        return text or "0"

    @Slot(str, result=str)
    def preview(self, text: str) -> str:
        try:
            return self._show(self._eval(text, self._degrees))
        except (ValueError, ZeroDivisionError):
            return ""

    @Slot(str, result=str)
    def solve(self, text: str) -> str:
        try:
            result = self._show(self._eval(text, self._degrees))
        except ZeroDivisionError:
            return "Can't divide by zero"
        except ValueError:
            return "Not a complete sum"
        entry = {"sum": text, "result": result}
        self._history = ([entry] + [h for h in self._history if h.get("sum") != text])[:50]
        deg = self._degrees

        def add(data: dict) -> None:
            hist = [h for h in data.get("history", []) if isinstance(h, dict) and "sum" in h and "result" in h]
            data["history"] = ([entry] + [h for h in hist if h.get("sum") != text])[:50]
            data.setdefault("degrees", deg)

        self._keep(add)
        self.changed.emit()
        return result

    @Slot(bool)
    def setDegrees(self, on: bool) -> None:
        deg = bool(on)
        self._degrees = deg

        def change(data: dict) -> None:
            data.setdefault("history", [])
            data["degrees"] = deg

        self._keep(change)
        self.changed.emit()

    @Slot()
    def clearHistory(self) -> None:
        self._history = []
        deg = self._degrees

        def change(data: dict) -> None:
            data["history"] = []
            data.setdefault("degrees", deg)

        self._keep(change)
        self.changed.emit()

    @Slot(str)
    def copy(self, text: str) -> None:
        QGuiApplication.clipboard().setText(text.replace(",", ""))

    @Slot(result=str)
    def pasted(self) -> str:
        """What's on the clipboard, if it's a sum: digits, operators, brackets and the names it knows."""
        text = (QGuiApplication.clipboard().text() or "").strip().replace("*", "×").replace("/", "÷")
        return text if text and len(text) <= 120 and re.fullmatch(r"[0-9.,+\-−×÷()%^!√πa-z\s]+", text) else ""
