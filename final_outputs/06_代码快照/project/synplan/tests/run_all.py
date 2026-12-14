"""测试跑器（无 pytest 依赖）：python -m synplan.tests.run_all

支持两种测试形态：
1. 模块级 test_ 前缀函数（既有风格）
2. unittest.TestCase 类（W4 仿真层起用；cls.__module__ 匹配防止误收集导入符号）
"""
import importlib
import sys
import traceback
import unittest

MODULES = [
    "synplan.tests.test_disambiguation",
    "synplan.tests.test_runtime_provider",
    "synplan.tests.test_edu_classify",
    "synplan.tests.test_metrics_kernels",
    "synplan.tests.test_network_matrix",
    "synplan.tests.test_simulation",
    "synplan.tests.test_agents4d",
]


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass
    total = passed = 0
    for name in MODULES:
        m = importlib.import_module(name)
        # 1) 模块级 test_ 函数
        for fn in sorted(dir(m)):
            if fn.startswith("test_") and callable(getattr(m, fn)):
                total += 1
                try:
                    getattr(m, fn)()
                    passed += 1
                except Exception:
                    print(f"FAIL {name}.{fn}")
                    traceback.print_exc(limit=3)
        # 2) unittest.TestCase 类
        for cls_name in sorted(dir(m)):
            cls = getattr(m, cls_name)
            if not (isinstance(cls, type) and issubclass(cls, unittest.TestCase)):
                continue
            if cls.__module__ != name:
                continue
            result = unittest.TestResult()
            suite = unittest.defaultTestLoader.loadTestsFromTestCase(cls)
            suite.run(result)
            n = result.testsRun
            total += n
            passed += n - len(result.failures) - len(result.errors)
            for _case, tb in result.failures + result.errors:
                print(f"FAIL {name}.{cls_name}: {tb.strip().splitlines()[-1]}")
    print(f"{passed}/{total} passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
