"""
Golden master test for the preprocessing, postprocessing, plots and comparison of scenarios,
the steps of the pipeline that run without a solver.

The frozen optimization results in tests/files/golden_master/frozen (created by
generate_frozen.py) contain the results of the preprocessing, so the preprocessing is compared
with them. After an intended change of the preprocessing, run generate_frozen.py again.

The postprocessing, the plots and the comparison of scenarios are run on the frozen results.
Their results are compared with the reference results in tests/files/golden_master/reference.
After an intended change of these results, create new reference results with
    UPDATE_GOLDEN=1 pytest tests/golden_master
and check the changes of the reference results before committing them.
See golden_master_common.py for the order of the steps after a change of the optimization.
"""

import shutil
from pathlib import Path

import matplotlib
import pandas as pd
import pytest
from golden_master_common import (
    ATOL,
    INPUT_FILES,
    REFERENCE_DIR,
    RTOL,
    check_against_reference,
    frozen_scenario_dir,
)

from pyromof import compare_scenarios, paths
from pyromof.postprocessing_functions import (
    load_duration_curve,
    measure_flexibility,
    plotting,
    postprocessing,
)
from pyromof.preprocessing_functions.preprocess import preprocess

# Input data with applied policies, written by the preprocessing into the scenario folder
PREPROCESSED_INPUT = Path(
    "meta_info", "input_preprocessed", "input_data_with_applied_policies.xlsx"
)

# The plots are only saved as files, no window is needed
matplotlib.use("Agg")


def prepare_workspace(work_dir, monkeypatch):
    """Redirects the working directory and the results folder to work_dir."""
    results_dir = work_dir / "results"
    monkeypatch.chdir(work_dir)
    # The scenario paths are built from paths.RESULTS_DIR, some modules import it directly
    for module in (paths, compare_scenarios, measure_flexibility):
        monkeypatch.setattr(module, "RESULTS_DIR", results_dir)
    return results_dir


def postprocess_frozen_results(input_file, results_dir):
    """
    Recreates the state after the optimization of input_file from the frozen results and runs
    the postprocessing. Returns the scenario folder.
    """
    frozen_dir = frozen_scenario_dir(input_file)
    scenario_dir = results_dir / frozen_dir.name
    shutil.copytree(frozen_dir, scenario_dir)
    # optimize saves a copy of the input data in meta_info, measure_flexibility reads it
    shutil.copy(input_file, scenario_dir / "meta_info" / "input_data.xlsx")
    # The postprocessing and the plots read the scenario from input_data.xlsx in the cwd
    shutil.copy(input_file, "input_data.xlsx")
    postprocessing.postprocess()
    return scenario_dir


@pytest.mark.parametrize("input_file", INPUT_FILES, ids=lambda file: file.stem)
def test_preprocess(input_file, tmp_path, monkeypatch):
    results_dir = prepare_workspace(tmp_path, monkeypatch)
    # The preprocessing reads input_data.xlsx from the working directory
    shutil.copy(input_file, "input_data.xlsx")
    _, _, scenario, epcs = preprocess()

    frozen_dir = frozen_scenario_dir(input_file)
    assert scenario == frozen_dir.name
    # The input data with applied policies is compared sheet by sheet
    expected_sheets = pd.read_excel(frozen_dir / PREPROCESSED_INPUT, sheet_name=None)
    actual_sheets = pd.read_excel(results_dir / scenario / PREPROCESSED_INPUT, sheet_name=None)
    assert actual_sheets.keys() == expected_sheets.keys()
    for sheet in expected_sheets:
        pd.testing.assert_frame_equal(
            expected_sheets[sheet], actual_sheets[sheet], rtol=RTOL, atol=ATOL, obj=sheet
        )
    # optimize saves the equivalent periodical costs of the preprocessing in this format
    expected_epcs = pd.read_csv(
        frozen_dir / "dumping_space" / "epcs_from_optimization.csv", sep=";", index_col=0
    )
    actual_epcs = pd.DataFrame(epcs.items(), columns=["object", "value"])
    pd.testing.assert_frame_equal(expected_epcs, actual_epcs, rtol=RTOL, atol=ATOL)


@pytest.mark.parametrize("input_file", INPUT_FILES, ids=lambda file: file.stem)
def test_postprocess_and_plot(input_file, tmp_path, monkeypatch):
    results_dir = prepare_workspace(tmp_path, monkeypatch)

    scenario_dir = postprocess_frozen_results(input_file, results_dir)
    plotting.plot_sequences_and_scalars()
    load_duration_curve.plot_load_duration_curves()

    output_files = sorted((scenario_dir / "results").iterdir())
    check_against_reference(output_files, REFERENCE_DIR / input_file.stem)


def test_compare_scenarios(tmp_path, monkeypatch):
    results_dir = prepare_workspace(tmp_path, monkeypatch)
    for input_file in INPUT_FILES:
        scenario_dir = postprocess_frozen_results(input_file, results_dir)
        # The comparison only uses the names of the folders, they are renamed to the input
        # files, so several input files can have the same scenario
        scenario_dir.rename(results_dir / input_file.stem)
    scenarios = [input_file.stem for input_file in INPUT_FILES]

    # compare_scenarios() has fixed scenario names, so its steps are called directly
    multiscenario_scalcosts = compare_scenarios.merge_scalars_from_scenarios(scenarios, results_dir)
    compare_scenarios.plot_cost_scalars_comparison(multiscenario_scalcosts, scenarios, results_dir)
    measure_flexibility.measure_flexibility(scenarios)

    # All files next to the scenario folders were created by the comparison
    output_files = sorted(file for file in results_dir.iterdir() if file.is_file())
    check_against_reference(output_files, REFERENCE_DIR / "compare_scenarios")
