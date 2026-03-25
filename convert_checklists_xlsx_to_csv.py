import os
import glob
import shutil
import pandas as pd


def convert_all_xlsx_to_csv(
    input_dir: str,
    output_dir: str,
    encoding: str = "utf-8-sig",
) -> list[str]:
    # Convert each workbook to a single CSV (first sheet only).
    # Ensure a clean output folder so reruns don't accumulate old CSVs.
    if os.path.exists(output_dir):
        shutil.rmtree(output_dir, ignore_errors=True)
    os.makedirs(output_dir, exist_ok=True)

    xlsx_files = sorted(glob.glob(os.path.join(input_dir, "*.xlsx")))
    if not xlsx_files:
        raise FileNotFoundError(f"No .xlsx files found in: {input_dir}")

    output_paths: list[str] = []

    for xlsx_path in xlsx_files:
        # Excel lock/temp files can start with "~$". Skip those.
        if os.path.basename(xlsx_path).startswith("~$"):
            continue
        base = os.path.splitext(os.path.basename(xlsx_path))[0]

        # Export only the first/main sheet to produce one CSV per workbook.
        df = pd.read_excel(xlsx_path, sheet_name=0, dtype=str)  # type: ignore[call-arg]
        out_path = os.path.join(output_dir, f"{base}.csv")
        df.to_csv(out_path, index=False, encoding=encoding)
        output_paths.append(out_path)

    return output_paths


if __name__ == "__main__":
    PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
    INPUT_DIR = os.path.join(PROJECT_ROOT, "Disclosure Checklists")
    OUTPUT_DIR = os.path.join(PROJECT_ROOT, "Disclosure Checklists CSV Output")

    converted = convert_all_xlsx_to_csv(INPUT_DIR, OUTPUT_DIR)
    print(f"Converted {len(converted)} CSV files into: {OUTPUT_DIR}")

