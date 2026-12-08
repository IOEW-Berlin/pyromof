"""
Creates the frozen optimization results for the golden master test.

For each golden input file in tests/files/golden_master/inputs, the optimization is run in a
temporary folder. Only the files that are read by the postprocessing and the plots are copied to
tests/files/golden_master/frozen/<input file>/<scenario>.
The results folder of the repository is not touched.

Run this script again when the preprocessing, the optimization or the input data template
changes:
    python tests/golden_master/generate_frozen.py
"""

import shutil
import tempfile
from pathlib import Path

from golden_master_common import FROZEN_DIR, INPUT_DIR, INPUT_FILES, REPO_DIR, run_optimization

# Folders of a scenario that are read by the postprocessing and the plots
FROZEN_FOLDERS = ["dumping_space", "meta_info/input_preprocessed"]


def generate_frozen():
    if not INPUT_FILES:
        raise FileNotFoundError(f"No golden input files found in {INPUT_DIR}")
    # Remove all old frozen results, so no folders of removed input files are left
    shutil.rmtree(FROZEN_DIR, ignore_errors=True)
    for input_file in INPUT_FILES:
        with tempfile.TemporaryDirectory() as tmp:
            scenario_dir = run_optimization(input_file, Path(tmp))
            # One folder per input file, so several input files can use the same scenario
            target_dir = FROZEN_DIR / input_file.stem / scenario_dir.name
            for folder in FROZEN_FOLDERS:
                shutil.copytree(scenario_dir / folder, target_dir / folder)
        print(f"{input_file.name} -> {target_dir.relative_to(REPO_DIR)}")


if __name__ == "__main__":
    generate_frozen()
