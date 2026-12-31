"""C6.2 checks both the lowering and the resulting executable."""
import json
import subprocess
from textwrap import dedent

from ese.compiler import compile_program
from ese.compiler.translate import Translator


def generated(source):
    return Translator(dedent(source), "bindings.py").generate()


def test_static_arguments_and_definite_assignments():
    code = generated("""
        def main():
            total = 0
            for i in range(4):
                total += twice(y=i)
            return total

        def twice(y, scale=2):
            if y < 0:
                increment = -y
            else:
                increment = y
            return increment * scale
    """)
    body = code[code.index("fn f0("):]
    assert "入口形参数量不符" in code and "入口形参数量不符" not in body
    assert "args:Vec" not in body and "f1(host,vec!" not in body
    assert "尚未赋值" not in body and "Option<Value>" not in body
    assert "binary(" not in body
    for op in ("checked_add", "checked_neg", "checked_mul"):
        assert op in body


def test_only_reads_reached_before_assignment_need_guards():
    code = generated("""
        def choose(flag):
            if flag:
                return 0
            else:
                x = 1
            for item in [2, 3]:
                if flag:
                    continue
                y = item
                x += y
            result = y
            y = 4
            return x, y, result
    """)
    assert code.count("尚未赋值") == 1
    assert "bindings.py:12:14: y 尚未赋值" in code


def test_dynamic_parameters_and_mixed_writes_keep_numeric_dispatch():
    code = generated("""
        def each(n):
            return n + 1

        def main():
            x = 1
            for i in range(2):
                x = each(x)
                x = 0.5
            return x
    """)
    assert 'binary("+"' in code
    # kernel.fixed returns an encoded value. It must keep its precision tag.
    code = generated("""
        def macro():
            x = kernel.fixed(2.5, precision="p")
            return x
    """)
    assert "let mut var0:Value;" in code
    assert "fn f1(" in generated("""
        def identity(x):
            return x
        BASE = 4
        VALUE = identity(BASE)
        def main():
            return VALUE
    """)


def test_compiled_bindings_and_integer_boundaries(tmp_path):
    source = dedent("""\
        def mark(events, value):
            events.append(value)
            return value

        def pair(a, b):
            return a, b

        def arithmetic(x, y):
            return x // y, x % y

        def branch(flag):
            if flag:
                n = 1
            return n

        def missing():
            return branch(False)

        def overflow():
            return 170141183460469231731687303715884105727 + 1

        def main():
            events = []
            p = pair(b=mark(events, 1), a=mark(events, 2))
            return (events, p, arithmetic(-7, 3), arithmetic(7, -3), arithmetic(-6, -3),
                    branch(True), False and 1 // 0, True or overflow(), 3 > 4 < 1 // 0,
                    -170141183460469231731687303715884105728 % -1)
    """)
    exe = compile_program(source, tmp_path, filename="bindings.py")
    assert json.loads(subprocess.check_output([exe])) == [
        [1, 2], [2, 1], [-3, 2], [-3, -2], [2, 0], 1, False, True, False, 0,
    ]
    for entry, expected in [
        ("missing", "bindings.py:14:12: n 尚未赋值"),
        ("overflow", "bindings.py:20:12: 整数溢出"),
        ("arithmetic", "bindings.py:8:1: 入口形参数量不符"),
    ]:
        result = subprocess.run([exe, entry], capture_output=True)
        assert result.returncode != 0 and expected in result.stderr.decode("utf8")
