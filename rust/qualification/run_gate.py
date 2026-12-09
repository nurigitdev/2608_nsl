"""Run an unchanged corpus comparison with the explicit R13-S04 test snapshot."""
import argparse
import importlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import snapshots


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("gate", choices=("compiler", "runtime", "security"))
    p.add_argument("--r13-s04-test-qualification", action="store_true", required=True)
    args, rest = p.parse_known_args()
    snapshots.select()
    module = importlib.import_module("check_" + args.gate)
    sys.argv = [str(module.__file__), *rest]
    module.main()


if __name__ == "__main__":
    main()
