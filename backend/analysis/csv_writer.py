import argparse
import csv
import io
import json
from pathlib import Path


def write_csv(header, rows, path=None):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(header)
    writer.writerows(rows)
    data = stream.getvalue()
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(data, encoding="utf-8-sig", newline="")
    return data


def export_file(convert):
    p = argparse.ArgumentParser()
    p.add_argument("json_file")
    p.add_argument("--output")
    args = p.parse_args()
    h, r = convert(json.loads(Path(args.json_file).read_text(encoding="utf-8-sig")))
    data = write_csv(h, r, args.output)
    print(data if not args.output else f"Exported {len(r)} rows -> {args.output}")
