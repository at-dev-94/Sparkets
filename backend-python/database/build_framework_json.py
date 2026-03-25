from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import load_workbook

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_DIR = PROJECT_ROOT / "Disclosure Checklists"
OUTPUT_DIR = Path(__file__).resolve().parent

FRAMEWORK_TO_FILES: dict[str, list[str]] = {
    "IFRS": [
        "IFRS_DC_2025.xlsx",
        "Listed_Co_DC_2025.xlsx",
    ],
    "FRS102": [
        "Charities_FRS102_DC_2025.xlsx",
        "LLP_FRS102_DC_2025.xlsx",
        "Private_Co_FRS102_2025.xlsx",
    ],
    "FRS102(1A)": [
        "FRS1021A_DC_2025.xlsx",
    ],
    "FRS105": [
        "FRS105_DC_2025.xlsx",
    ],
}


def workbook_to_json(path: Path) -> dict:
    wb = load_workbook(path, data_only=False)
    workbook_payload: dict[str, object] = {
        "fileName": path.name,
        "sheets": [],
    }

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows: list[list[object]] = []
        for row in ws.iter_rows(
            min_row=1,
            max_row=ws.max_row,
            min_col=1,
            max_col=ws.max_column,
            values_only=True,
        ):
            rows.append(list(row))
        workbook_payload["sheets"].append(
            {
                "name": sheet_name,
                "maxRow": ws.max_row,
                "maxColumn": ws.max_column,
                "rows": rows,
            }
        )
    return workbook_payload


def framework_output_name(framework: str) -> str:
    mapping = {
        "IFRS": "ifrs.json",
        "FRS102": "frs102.json",
        "FRS102(1A)": "frs102_1a.json",
        "FRS105": "frs105.json",
    }
    return mapping[framework]


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    generated_files: list[str] = []
    missing_files: list[str] = []

    for framework, file_names in FRAMEWORK_TO_FILES.items():
        framework_payload: dict[str, object] = {
            "framework": framework,
            "generatedAt": datetime.now(timezone.utc).isoformat(),
            "sourceFolder": str(SOURCE_DIR),
            "workbooks": [],
        }
        for file_name in file_names:
            source_path = SOURCE_DIR / file_name
            if not source_path.exists():
                missing_files.append(file_name)
                continue
            framework_payload["workbooks"].append(workbook_to_json(source_path))

        output_path = OUTPUT_DIR / framework_output_name(framework)
        output_path.write_text(
            json.dumps(framework_payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        generated_files.append(output_path.name)

    index_payload = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "sourceFolder": str(SOURCE_DIR),
        "frameworks": list(FRAMEWORK_TO_FILES.keys()),
        "generatedFiles": generated_files,
        "missingSourceFiles": missing_files,
        "fileClassification": FRAMEWORK_TO_FILES,
    }
    (OUTPUT_DIR / "framework_index.json").write_text(
        json.dumps(index_payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print("Generated:", ", ".join(generated_files + ["framework_index.json"]))
    if missing_files:
        print("Missing source files:", ", ".join(missing_files))


if __name__ == "__main__":
    main()
