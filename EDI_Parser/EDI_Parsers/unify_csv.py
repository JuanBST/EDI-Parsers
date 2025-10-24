import argparse
import csv
from pathlib import Path
from typing import List, Dict, Set
def unify_csv_files(input_dir, output_file):
    """Unify CSV files in a directory. Returns True if successful."""
    try:
        in_dir = Path(input_dir).expanduser().resolve()
        out_csv = Path(output_file).expanduser().resolve()
        
        csvs = list_csvs(in_dir)
        if not csvs:
            return False
            
        headers = collect_union_headers(csvs)
        if not headers:
            return False
            
        stream_concat_csvs(csvs, out_csv, headers)
        return True
    except Exception as e:
        print(f"Error unifying CSV files: {e}")
        return False

def list_csvs(folder: Path) -> List[Path]:
    return sorted([p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".csv"])

def collect_union_headers(paths: List[Path]) -> List[str]:
    union: List[str] = []
    seen: Set[str] = set()
    for path in paths:
        with path.open("r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames:
                for h in reader.fieldnames:
                    if h not in seen:
                        seen.add(h)
                        union.append(h)
    return union

def stream_concat_csvs(paths: List[Path], out_path: Path, headers: List[str]) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as out_f:
        writer = csv.DictWriter(out_f, fieldnames=headers)
        writer.writeheader()
        for path in paths:
            with path.open("r", newline="", encoding="utf-8") as in_f:
                reader = csv.DictReader(in_f)
                for row in reader:
                    # re-map row to union headers; missing keys -> ""
                    out_row = {h: row.get(h, "") for h in headers}
                    writer.writerow(out_row)

def main():
    ap = argparse.ArgumentParser(description="Unify all CSVs in a folder into one CSV using union of columns.")
    ap.add_argument("input_dir", help="Folder containing CSV files")
    ap.add_argument("output_csv", help="Path to the combined CSV to write")
    args = ap.parse_args()

    in_dir = Path(args.input_dir).expanduser().resolve()
    out_csv = Path(args.output_csv).expanduser().resolve()
    if not in_dir.is_dir():
        raise SystemExit(f"[ERROR] Input directory not found: {in_dir}")

    csvs = list_csvs(in_dir)
    if not csvs:
        raise SystemExit(f"[ERROR] No .csv files found in {in_dir}")

    print(f"[INFO] Found {len(csvs)} CSV(s). Computing union of headers...")
    headers = collect_union_headers(csvs)
    if not headers:
        raise SystemExit("[ERROR] Could not determine headers from input CSVs.")

    print(f"[INFO] Union has {len(headers)} columns. Writing {out_csv.name} ...")
    stream_concat_csvs(csvs, out_csv, headers)
    print(f"[DONE] Wrote combined CSV: {out_csv}")

if __name__ == "__main__":
    main()
