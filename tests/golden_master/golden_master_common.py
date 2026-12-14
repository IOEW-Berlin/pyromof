"""
Paths and functions shared by the golden master tests and generate_frozen.py, including the
functions to compare results with reference results.

The golden master test has two stages:
- The frozen optimization results in tests/files/golden_master/frozen are created by
  generate_frozen.py from the golden input files in tests/files/golden_master/inputs.
  test_golden_master_optimize.py runs the optimization again and compares it with them.
  It needs the solver set in optimize.py.
- test_golden_master_frozen.py compares the preprocessing with the frozen results. It runs the
  postprocessing, the plots and the comparison of scenarios on the frozen results and compares
  them with tests/files/golden_master/reference.

After an intended change of the preprocessing, the optimization or the input data template:
1. Run python tests/golden_master/generate_frozen.py
2. Create new reference results with UPDATE_GOLDEN=1 pytest tests/golden_master,
   as they are based on the frozen results.
"""

import base64
import json
import math
import os
import shutil
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd
from oemof.solph import EnergySystem, Model
from pyomo.environ import SolverFactory

from pyromof import optimize

REPO_DIR = Path(__file__).resolve().parents[2]
GOLDEN_MASTER_DIR = REPO_DIR / "tests" / "files" / "golden_master"
INPUT_DIR = GOLDEN_MASTER_DIR / "inputs"
INPUT_FILES = sorted(INPUT_DIR.glob("golden_input_data_*.xlsx"))
FROZEN_DIR = GOLDEN_MASTER_DIR / "frozen"
REFERENCE_DIR = GOLDEN_MASTER_DIR / "reference"
# The objective and the solver settings (solver, options, version) of the frozen optimization,
# saved by generate_frozen.py in the scenario folder
OBJECTIVE_FILE = "objective.csv"

UPDATE_GOLDEN = os.environ.get("UPDATE_GOLDEN") == "1"
# Numbers may differ slightly between operating systems
RTOL = 1e-9
ATOL = 1e-9


def only_subfolder(folder, input_file):
    """Returns the only subfolder of folder, its name is the scenario of input_file."""
    subfolders = list(folder.iterdir())
    if len(subfolders) != 1:
        raise RuntimeError(f"Expected one scenario folder for {input_file.name}: {subfolders}")
    return subfolders[0]


def frozen_scenario_dir(input_file):
    """Returns the folder with the frozen optimization results of an input file."""
    return only_subfolder(FROZEN_DIR / input_file.stem, input_file)


def run_optimization(input_file, work_dir):
    """
    Runs the optimization for one input file inside work_dir and returns the scenario folder and
    the solver, its options set in optimize.py and its version.
    optimize reads input_data.xlsx from the current working directory and writes the results
    to ROOT_PATH/results, so both are redirected to work_dir.
    """
    shutil.copy(input_file, work_dir / "input_data.xlsx")
    previous_cwd = Path.cwd()
    os.chdir(work_dir)
    try:
        # The optimization asks whether the network should be shown in a dash app
        with (
            mock.patch("builtins.input", return_value="no"),
            mock.patch.object(optimize, "ROOT_PATH", work_dir),
            # Solves as usual, but records the call to know the solver and its options
            mock.patch.object(Model, "solve", autospec=True, side_effect=Model.solve) as solve,
        ):
            optimize.optimize()
    finally:
        os.chdir(previous_cwd)
    solve_arguments = solve.call_args.kwargs
    version = SolverFactory(solve_arguments["solver"]).version()
    solver_settings = {
        "solver": solve_arguments["solver"],
        # As text, so the options can be saved in a csv and compared
        "solver options": json.dumps(solve_arguments.get("cmdline_options", {}), sort_keys=True),
        "solver version": ".".join(map(str, version)) if version else "unknown",
    }
    return only_subfolder(work_dir / "results", input_file), solver_settings


def read_meta_results(scenario_dir):
    """
    Returns objective and solver status of an optimization. The es_dump is only read directly
    after the optimization that wrote it, as it may not be readable with other package versions.
    """
    es = EnergySystem()
    es.restore(scenario_dir / "dumping_space", "es_dump.oemof")
    return es.results["meta"]


def decode_binary_arrays(value):
    """Plotly saves arrays as base64 strings, they are converted to lists to compare them."""
    if isinstance(value, dict) and "bdata" in value:
        return np.frombuffer(base64.b64decode(value["bdata"]), dtype=value["dtype"]).tolist()
    if isinstance(value, dict):
        return {key: decode_binary_arrays(item) for key, item in value.items()}
    if isinstance(value, list):
        return [decode_binary_arrays(item) for item in value]
    return value


def read_figure(html_file):
    """
    Reads data and layout of a plotly figure from a html file. The html file itself is not
    compared, as it contains the plotly library and a random id.
    """
    html = html_file.read_text(encoding="utf-8")
    # The figure is passed to the last call of Plotly.newPlot(id, data, layout, config)
    rest = html[html.rindex("Plotly.newPlot(") :]
    rest = rest[rest.index(",") + 1 :].lstrip()
    decoder = json.JSONDecoder()
    data, end = decoder.raw_decode(rest)
    rest = rest[end:].lstrip().removeprefix(",").lstrip()
    layout, _ = decoder.raw_decode(rest)
    # The default design of plotly depends on the plotly version, not on pyromof
    layout.pop("template", None)
    return decode_binary_arrays({"data": data, "layout": layout})


def assert_equal_with_tolerance(expected, actual, location, rtol=RTOL, atol=ATOL):
    """Compares two figures recursively, numbers are compared with a tolerance."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        assert expected.keys() == actual.keys(), f"Different keys at {location}"
        for key in expected:
            assert_equal_with_tolerance(expected[key], actual[key], f"{location}/{key}", rtol, atol)
    elif isinstance(expected, list) and isinstance(actual, list):
        assert len(expected) == len(actual), f"Different lengths at {location}"
        for i, (expected_item, actual_item) in enumerate(zip(expected, actual)):
            assert_equal_with_tolerance(expected_item, actual_item, f"{location}[{i}]", rtol, atol)
    elif all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (expected, actual)):
        both_nan = math.isnan(expected) and math.isnan(actual)
        assert both_nan or math.isclose(expected, actual, rel_tol=rtol, abs_tol=atol), (
            f"Different values at {location}: {expected} != {actual}"
        )
    else:
        assert expected == actual, f"Different values at {location}: {expected} != {actual}"


def read_csv(csv_file):
    """Reads a csv file, an empty file (e.g. no activated policies) gives an empty table."""
    if not csv_file.read_text(encoding="utf-8").strip():
        return pd.DataFrame()
    return pd.read_csv(csv_file, sep=";")


def reference_name(output_file):
    """Of html files only the figure is saved as json, all other files are saved as they are."""
    if output_file.suffix == ".html":
        return output_file.stem + ".json"
    return output_file.name


def check_against_reference(output_files, reference_dir, rtol=RTOL, atol=ATOL):
    """
    Compares the output files with the reference files. csv files and figures are compared
    with the tolerances rtol and atol, of png files only the existence is checked.
    With UPDATE_GOLDEN=1, the output files are saved as new reference files instead.
    """
    if UPDATE_GOLDEN:
        shutil.rmtree(reference_dir, ignore_errors=True)
        reference_dir.mkdir(parents=True)
        for output_file in output_files:
            target = reference_dir / reference_name(output_file)
            if output_file.suffix == ".html":
                target.write_text(json.dumps(read_figure(output_file), indent=1), "utf-8")
            else:
                shutil.copy(output_file, target)
        return

    assert reference_dir.exists(), (
        f"No reference results in {reference_dir}, create them with UPDATE_GOLDEN=1"
    )
    reference_names = {file.name for file in reference_dir.iterdir()}
    outputs = {reference_name(file): file for file in output_files}
    # All differences are collected, so the whole extent of a change is shown at once
    differences = [f"{name}: not created" for name in sorted(reference_names - outputs.keys())]
    differences += [
        f"{name}: not in the reference" for name in sorted(outputs.keys() - reference_names)
    ]
    for name in sorted(outputs.keys() & reference_names):
        output_file, reference_file = outputs[name], reference_dir / name
        try:
            if output_file.suffix == ".csv":
                pd.testing.assert_frame_equal(
                    read_csv(reference_file),
                    read_csv(output_file),
                    check_exact=False,
                    rtol=rtol,
                    atol=atol,
                    obj=output_file.name,
                )
            elif output_file.suffix == ".html":
                expected = json.loads(reference_file.read_text("utf-8"))
                actual = read_figure(output_file)
                assert_equal_with_tolerance(expected, actual, output_file.name, rtol, atol)
        except AssertionError as error:
            # The messages already contain the file name. The full columns, which pandas
            # prints for differences in csv files, are left out, the first difference is kept.
            lines = str(error).splitlines()
            skipped = ("[index]", "[left]", "[right]")
            differences.append(" ".join(line for line in lines if not line.startswith(skipped)))
    number_of_files = len(reference_names | outputs.keys())
    assert not differences, (
        f"{len(differences)} of {number_of_files} files differ from the reference "
        "(values are given as reference != created):\n" + "\n".join(differences)
    )
