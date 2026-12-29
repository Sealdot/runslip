"""Inspect one unfrozen JSON data file. Optionally write a distinct, private copy."""
import argparse
import json
import os
import re
from pathlib import Path


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def reject_number(value):
    raise ValueError("non-standard JSON number")


def parse(raw):
    return json.loads(raw, object_pairs_hook=unique, parse_constant=reject_number,
                      parse_int=str, parse_float=str)


def compact(raw):
    source = parse(raw)
    if not isinstance(source, (dict, list)):
        raise ValueError("expected JSON object or array")
    # Copy every string and numeric literal verbatim, including escape spelling.
    result = re.sub(r'"(?:[^"\\]|\\.)*"|[ \t\r\n]+',
                    lambda m: m[0] if m[0].startswith('"') else '', raw)
    if parse(result) != source:
        raise ValueError("data changed")
    return result


def inspect(path, out=None):
    if not path.is_file() or path.is_symlink():
        raise ValueError("regular input file required")
    raw = path.read_bytes()
    data = compact(raw.decode("utf-8")).encode("utf-8")
    create = out is not None and data != raw
    if create:
        with open(out, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
            stream.write(data)
    return dict(source_bytes=len(raw), compact_bytes=len(data), created=create)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", type=Path, help="new file only, skipped when unchanged")
    args = parser.parse_args()
    try:
        print(json.dumps(inspect(args.input, args.out)))
    except (ValueError, RecursionError):
        parser.exit(2, "Use a regular UTF-8 JSON object or array with unique keys. No conversion.\n")
    except OSError:
        parser.exit(2, "Check the input, permissions and whether the output already exists.\n")
