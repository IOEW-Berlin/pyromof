"""
Checks that the golden input files have the same structure as the input data template
docs/input_data_template.xlsx: the same components, policies and columns. Only the values may
differ.

pyromof ignores components it does not know, e.g. a component that was renamed in the template.
Without this test, such a component would silently be missing in the golden master test.
If the test fails, adjust the golden input files in Excel and run update_golden_master.py.
"""

import pandas as pd
import pytest
from golden_master_common import INPUT_FILES, REPO_DIR

TEMPLATE = REPO_DIR / "docs" / "input_data_template.xlsx"
# The column with the names of the rows of each sheet
KEY_COLUMNS = {
    "general": "label",
    "sink": "label",
    "source": "label",
    "converter": "label",
    "storage": "label",
    "policies": "policy",
}


def read_structure(file):
    """Returns the names of the rows and the columns of each sheet."""
    sheets = pd.read_excel(file, sheet_name=list(KEY_COLUMNS))
    return {
        sheet: {
            "label": set(data[KEY_COLUMNS[sheet]].dropna().astype(str)),
            # Columns without a name hold units, comments are free text
            "column": {
                str(column)
                for column in data.columns
                if not str(column).startswith("Unnamed") and column != "comment"
            },
        }
        for sheet, data in sheets.items()
    }


@pytest.mark.parametrize("input_file", INPUT_FILES, ids=lambda file: file.stem)
def test_structure(input_file):
    golden = read_structure(input_file)
    template = read_structure(TEMPLATE)
    # All differences are collected, so the whole extent of a change is shown at once
    differences = []
    for sheet in KEY_COLUMNS:
        for kind in ["label", "column"]:
            missing = template[sheet][kind] - golden[sheet][kind]
            unknown = golden[sheet][kind] - template[sheet][kind]
            differences += [f"{sheet}: {kind} '{name}' is missing" for name in sorted(missing)]
            differences += [
                f"{sheet}: {kind} '{name}' is not in the template" for name in sorted(unknown)
            ]
    assert not differences, (
        f"{input_file.name} differs in its structure from {TEMPLATE.name}:\n"
        + "\n".join(differences)
        + "\nAdjust it in Excel and run update_golden_master.py."
    )
