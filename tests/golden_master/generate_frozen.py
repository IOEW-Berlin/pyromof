"""
Creates the frozen optimization results for the golden master test.

For each golden input file in tests/files/golden_master/inputs, the optimization is run in a
temporary folder. Only the files that are read by the postprocessing and the plots are copied to
tests/files/golden_master/frozen/<input file>/<scenario>.
The results folder of the repository is not touched.

Run this script again when the input data template or optimize.py changes:
    python tests/golden_master/generate_frozen.py
"""

import os
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from pyromof import optimize

REPO_DIR = Path(__file__).resolve().parents[2]
GOLDEN_MASTER_DIR = REPO_DIR / "tests" / "files" / "golden_master"
INPUT_DIR = GOLDEN_MASTER_DIR / "inputs"
INPUT_FILES = sorted(INPUT_DIR.glob("golden_input_data_*.xlsx"))
FROZEN_DIR = GOLDEN_MASTER_DIR / "frozen"

# Folders of a scenario that are read by the postprocessing and the plots
FROZEN_FOLDERS = ["dumping_space", "meta_info/input_preprocessed"]


def run_optimization(input_file, work_dir):
    """
    Runs the optimization for one input file inside work_dir and returns the scenario folder.
    optimize reads input_data.xlsx from the current working directory and writes the results
    to ROOT_PATH/results, so both are redirected to work_dir.
    """
    shutil.copy(input_file, work_dir / "input_data.xlsx")
    previous_cwd = Path.cwd()
    os.chdir(work_dir)
    try:
        with mock.patch.object(optimize, "ROOT_PATH", work_dir):
            optimize.optimize()
    finally:
        os.chdir(previous_cwd)
    scenario_dirs = list((work_dir / "results").iterdir())
    if len(scenario_dirs) != 1:
        raise RuntimeError(f"Expected one scenario folder for {input_file.name}: {scenario_dirs}")
    return scenario_dirs[0]


def generate_frozen():
    if not INPUT_FILES:
        raise FileNotFoundError(f"No golden input files found in {INPUT_DIR}")
    # Remove all old frozen results, so no folders of removed input files are left
    shutil.rmtree(FROZEN_DIR, ignore_errors=True)
    # The optimization asks whether the network should be shown in a dash app
    with mock.patch("builtins.input", return_value="no"):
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
