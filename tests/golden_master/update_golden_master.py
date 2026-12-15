"""
Updates the frozen optimization results and the reference results of the golden master tests
after an intended change, if you accept the changes:
    python tests/golden_master/update_golden_master.py

1. The tests that read the frozen results are run. If they fail, the postprocessing, the plots or
   the comparison of scenarios have changed.
2. The optimization of each golden input file in tests/files/golden_master/inputs is run in a
   temporary folder. The changes compared to the frozen results are printed, with the tolerances
   of the test of the optimization.
3. If anything has changed, you are asked whether to accept it. Then the frozen results of the
   changed input files are replaced and the reference results are updated.

Frozen results without changes are kept, so another, equally good solution of the solver (e.g.
another hourly dispatch) does not change them. The frozen results in
tests/files/golden_master/frozen/<input file>/<scenario> only contain the files that are read by
the postprocessing and the plots, together with the objective and the solver settings.
The results folder of the repository is not touched.
Check the changes with git diff before committing them.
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
    """Runs the tests that read the frozen results, with update=True they save a new reference."""
    # In a new process, as UPDATE_GOLDEN is read when golden_master_common is imported
    env = {**os.environ, "UPDATE_GOLDEN": "1" if update else "0"}
    command = [sys.executable, "-m", "pytest", "-q", FROZEN_TESTS]
    return subprocess.run(command, env=env).returncode == 0


def freeze(input_file, frozen_dir):
    """Runs the optimization of input_file and saves its frozen results in frozen_dir."""
    with tempfile.TemporaryDirectory() as tmp:
        scenario_dir, solver_settings = run_optimization(input_file, Path(tmp))
        # One folder per input file, so several input files can use the same scenario
        target_dir = frozen_dir / input_file.stem / scenario_dir.name
        for folder in FROZEN_FOLDERS:
            shutil.copytree(scenario_dir / folder, target_dir / folder)
        # The objective is saved as csv, so the test of the optimization can compare it
        # without reading the es_dump, which depends on the package versions.
        # The solver settings are saved, so the test can check that it uses the same ones.
        objective = read_meta_results(scenario_dir)["objective"]
        pd.DataFrame([{"objective": objective, **solver_settings}]).to_csv(
            target_dir / OBJECTIVE_FILE, sep=";", index=False
        )
    return target_dir


def find_changes(input_file, new_dir):
    """Returns the changes of the new frozen results of an input file, as old != new."""
    try:
        old_dir = frozen_scenario_dir(input_file)
    except FileNotFoundError:
        return ["no frozen results so far"]
    old, new = (
        pd.read_csv(folder / OBJECTIVE_FILE, sep=";", dtype={"solver version": str}).iloc[0]
        for folder in (old_dir, new_dir)
    )
    changes = [
        f"{name}: {old[name]} != {new[name]}"
        for name in ["solver", "solver options"]
        if old[name] != new[name]
    ]
    if not math.isclose(old["objective"], new["objective"], rel_tol=OBJECTIVE_RTOL):
        changes.append(f"objective: {old['objective']} != {new['objective']}")
    old_values = investments_and_flow_sums(old_dir)
    new_values = investments_and_flow_sums(new_dir)
    for name in old_values:
        changes += find_differences(old_values[name], new_values[name], name)
    return changes


def update_golden_master():
    if not INPUT_FILES:
        raise FileNotFoundError(f"No golden input files found in {INPUT_DIR}")
    print("Running the tests on the frozen results")
    tests_passed = run_frozen_tests(update=False)

    with tempfile.TemporaryDirectory() as tmp:
        new_frozen_dir = Path(tmp)
        changed_files = []
        for input_file in INPUT_FILES:
            changes = find_changes(input_file, freeze(input_file, new_frozen_dir))
            print(
                f"{input_file.name}:\n" + ("\n".join(f"  {c}" for c in changes) or "  no changes")
            )
            if changes:
                changed_files.append(input_file)
        # Frozen results of input files that no longer exist
        input_names = {input_file.stem for input_file in INPUT_FILES}
        removed_dirs = [folder for folder in FROZEN_DIR.glob("*") if folder.name not in input_names]
        for folder in removed_dirs:
            print(f"{folder.name}: input file removed")

        if tests_passed and not changed_files and not removed_dirs:
            print("Nothing has changed, the frozen results and the reference are up to date.")
            return
        if not tests_passed:
            print(
                "The tests on the frozen results failed (see above). Apart from new input files, "
                "this means that the postprocessing, the plots or the comparison of scenarios "
                "have changed."
            )
        try:
            answer = input(
                "Accept the changes and update the frozen results and the reference? (y/n) "
            )
        except EOFError:
            # E.g. in the output panel of an editor, where nothing can be entered
            raise SystemExit(
                "No input possible, nothing was changed. Run the script in a terminal:\n"
                "    python tests/golden_master/update_golden_master.py"
            )
        if answer.strip().lower() not in ["y", "yes", "j", "ja"]:
            print("Nothing was changed.")
            return

        for folder in removed_dirs:
            shutil.rmtree(folder)
        for input_file in changed_files:
            shutil.rmtree(FROZEN_DIR / input_file.stem, ignore_errors=True)
            shutil.copytree(new_frozen_dir / input_file.stem, FROZEN_DIR / input_file.stem)

    print("Updating the reference")
    if not run_frozen_tests(update=True):
        raise SystemExit("Updating the reference failed, see the output of the tests above.")
    print("Done. Check the changes with git diff before committing them.")


if __name__ == "__main__":
    update_golden_master()
