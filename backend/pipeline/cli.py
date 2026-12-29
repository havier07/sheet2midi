"""Local Sheet2Midi compiler entry point."""
import argparse
from pathlib import Path

from lxml import etree

from .compiler import DeterministicMidiCompiler


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compile a symbolic score to SMF 1, MEI and sync_map 2.1")
    parser.add_argument("input_file", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = DeterministicMidiCompiler().compile(args.input_file, args.out)
    except (OSError, RuntimeError, ValueError, etree.Error) as exc:
        parser.exit(1, f"sheet2midi: {exc}\n")
    sync = result.sync_map
    print(f"{args.out} | {len(sync.events)} events | PPQN {sync.ppqn} | "
          f"max drift {float(result.max_error_ms):.9g} ms")
    for warning in sync.warnings:
        print(f"warning: {warning}")


if __name__ == "__main__":
    main()
