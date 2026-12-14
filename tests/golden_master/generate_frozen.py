"""
Creates the frozen optimization results for the golden master test.

For each golden input file in tests/files/golden_master/inputs, the optimization is run in a
temporary folder. Only the files that are read by the postprocessing and the plots are copied to
tests/files/golden_master/frozen/<input file>/<scenario>, together with the objective and the
solver settings (solver, options, version).
The results folder of the repository is not touched.
The changes compared to the old frozen results are printed, with the tolerances of the test of
the optimization. Check that each change is intended before committing the new results.
Even without changes the hourly dispatch may differ, as the solver may find another, equally good
solution. So afterwards the reference of the tests that read the frozen results is updated, too.
Before, these tests are run on the old frozen results. If they fail, the postprocessing or the
plots have changed as well and the script stops, so this change is not hidden in the update.

Run this script again when the preprocessing, the optimization or the input data template
changes:
    python tests/golden_master/generate_frozen.py
"""

import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd
from golden_master_common import (
    FROZEN_DIR,
    INPUT_DIR,
    INPUT_FILES,
    OBJECTIVE_FILE,
    REPO_DIR,
    frozen_scenario_dir,
    read_meta_results,
    run_optimization,
)
from test_golden_master_optimize import (
    OBJECTIVE_RTOL,
    find_differences,
    investments_and_flow_sums,
)

# Folders of a scenario that are read by the postprocessing and the plots
FROZEN_FOLDERS = ["dumping_space", "meta_info/input_preprocessed"]
# The tests that read the frozen results and compare them with their reference
FROZEN_TESTS = Path(__file__).parent / "test_golden_master_frozen.py"


def run_frozen_tests(update):
    """Runs the tests that read the frozen results, with update=True they update the reference."""
    # In a new process, as UPDATE_GOLDEN is read when golden_master_common is imported
    env = {**os.environ, "UPDATE_GOLDEN": "1" if update else "0"}
    return subprocess.run([sys.executable, "-m", "pytest", "-q", FROZEN_TESTS], env=env).returncode


def read_frozen_values(input_file):
    """Returns objective, investments and flow sums of the frozen results, or None."""
    try:
        scenario_dir = frozen_scenario_dir(input_file)
    except FileNotFoundError:
        return None
    objective = pd.read_csv(scenario_dir / OBJECTIVE_FILE, sep=";")["objective"].item()
    return {"objective": objective, **investments_and_flow_sums(scenario_dir)}


def print_changes(old, new):
    """Prints the differences between the old and the new frozen results."""
    if old is None:
        print("  no old frozen results")
        return
    changes = []
    if not math.isclose(old["objective"], new["objective"], rel_tol=OBJECTIVE_RTOL):
        changes.append(f"objective: {old['objective']} != {new['objective']}")
    for name in ["investment", "flow sum"]:
        changes += find_differences(old[name], new[name], name)
    print("\n".join(f"  {change}" for change in changes) or "  no changes")


def generate_frozen():
    if not INPUT_FILES:
        raise FileNotFoundError(f"No golden input files found in {INPUT_DIR}")
    # Read before they are removed, to show the changes afterwards
    old_values = {input_file: read_frozen_values(input_file) for input_file in INPUT_FILES}
    # Without old frozen results for every input file the tests cannot pass, so they are skipped
    if None not in old_values.values() and run_frozen_tests(update=False) != 0:
        raise SystemExit(
            "The tests fail already on the old frozen results, so the postprocessing, the plots or "
            "their reference have changed. Clarify this first and update the reference with\n"
            '    UPDATE_GOLDEN=1 pytest tests/golden_master -m "not solver"'
        )
    # Remove all old frozen results, so no folders of removed input files are left
    shutil.rmtree(FROZEN_DIR, ignore_errors=True)
    for input_file in INPUT_FILES:
        with tempfile.TemporaryDirectory() as tmp:
            scenario_dir, solver_settings = run_optimization(input_file, Path(tmp))
            # One folder per input file, so several input files can use the same scenario
            target_dir = FROZEN_DIR / input_file.stem / scenario_dir.name
            for folder in FROZEN_FOLDERS:
                shutil.copytree(scenario_dir / folder, target_dir / folder)
            # The objective is saved as csv, so the test of the optimization can compare it
            # without reading the es_dump, which depends on the package versions.
            # The solver settings are saved, so the test can check that it uses the same ones.
            objective = read_meta_results(scenario_dir)["objective"]
            pd.DataFrame([{"objective": objective, **solver_settings}]).to_csv(
                target_dir / OBJECTIVE_FILE, sep=";", index=False
            )
        print(f"{input_file.name} -> {target_dir.relative_to(REPO_DIR)}")
        print_changes(old_values[input_file], read_frozen_values(input_file))
    print("Updating the reference of the tests that read the frozen results")
    if run_frozen_tests(update=True) != 0:
        raise SystemExit("Updating the reference failed, see the output of the tests above.")


if __name__ == "__main__":
    generate_frozen()
