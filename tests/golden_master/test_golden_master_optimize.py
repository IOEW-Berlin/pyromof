"""
Golden master test for the optimization. It needs the solver set in optimize.py and is marked
with solver, so it can be left out with
    pytest tests/golden_master -m "not solver"

The optimization of each golden input file is run again and compared with the frozen results in
tests/files/golden_master/frozen. A model with integer decisions can have several equally good
solutions, so the hourly dispatch is not compared, only:
- the objective, with a relative tolerance of 0.02 % (OBJECTIVE_RTOL), twice the accuracy of the
  solver, as both the frozen and the new objective may deviate from the optimum
- the investments and the sum of each flow, with a relative tolerance of 1 % and an absolute
  tolerance of 1 (RTOL, ATOL). Investments without costs are left out, as every size above the
  needed capacity is equally good for the solver.
The test fails if the solver or its options in optimize.py differ from those of the frozen
results. It assumes that the solver is accurate to at least 0.01 %, with a larger MIPGap it may
fail although nothing is wrong. Another solver version is only noted in the message, as it may
explain small differences.
After an intended change of the optimization, run generate_frozen.py again.
"""

import math

import numpy as np
import pandas as pd
import pytest
from golden_master_common import (
    INPUT_FILES,
    OBJECTIVE_FILE,
    frozen_scenario_dir,
    read_meta_results,
    run_optimization,
)
from pyomo.opt import TerminationCondition

# The solver may stop slightly before the optimum, e.g. Gurobi at 0.01 % (default MIPGap).
# The frozen and the new objective may each deviate by this, so twice the value is allowed.
OBJECTIVE_RTOL = 2e-4
# Equally good solutions may differ slightly in investments and flows
RTOL = 1e-2
ATOL = 1

pytestmark = pytest.mark.solver


def investments_and_flow_sums(scenario_dir):
    """
    Returns the investments with costs and the sum of each flow over the optimized time period.
    """
    dumping_space = scenario_dir / "dumping_space"
    scalars = pd.read_csv(dumping_space / "scalars.csv", sep=";", index_col=0)
    sequences = pd.read_csv(dumping_space / "sequences.csv", sep=";", index_col=0)
    epcs = pd.read_csv(dumping_space / "epcs_from_optimization.csv", sep=";", index_col="object")
    investments = scalars.loc["invest"]
    # The component is the part of the label before " to ", e.g. "chp to b_electricity"
    components = investments.index.str.split(" to ").str[0]
    # Without costs every size above the needed capacity is equally good, so the size is arbitrary
    has_costs = epcs["value"].reindex(components).fillna(0).to_numpy() > 0
    return {"investment": investments[has_costs], "flow sum": sequences.sum()}


def find_differences(expected, actual, name):
    """Returns a message for each value that differs, values are given as reference != created."""
    missing = expected.index.symmetric_difference(actual.index)
    if not missing.empty:
        return [f"{name}: not in both results: {list(missing)}"]
    actual = actual[expected.index]
    close = np.isclose(expected, actual, rtol=RTOL, atol=ATOL, equal_nan=True)
    return [
        f"{name} {key}: {e} != {a}"
        for key, e, a, ok in zip(expected.index, expected, actual, close)
        if not ok
    ]


@pytest.mark.parametrize("input_file", INPUT_FILES, ids=lambda file: file.stem)
def test_optimize(input_file, tmp_path):
    scenario_dir, solver_settings = run_optimization(input_file, tmp_path)
    frozen_dir = frozen_scenario_dir(input_file)
    assert scenario_dir.name == frozen_dir.name
    # Read as text, so a version like 2.10 is not turned into the number 2.1
    frozen = pd.read_csv(frozen_dir / OBJECTIVE_FILE, sep=";", dtype={"solver version": str})
    # Different solvers or solver options may lead to different, equally good solutions
    for name in ["solver", "solver options"]:
        value = solver_settings[name]
        assert value == frozen[name].item(), (
            f"The frozen results were created with {name} {frozen[name].item()}, but optimize.py "
            f"uses {value}. Run generate_frozen.py again."
        )

    # An infeasible model does not raise an error in optimize, so the status is checked first
    meta_results = read_meta_results(scenario_dir)
    termination = meta_results["solver"]["Termination condition"]
    assert termination == TerminationCondition.optimal, f"No optimal solution: {termination}"

    # All differences are collected, so the whole extent of a change is shown at once
    differences = []
    expected_objective = frozen["objective"].item()
    objective = meta_results["objective"]
    if not math.isclose(expected_objective, objective, rel_tol=OBJECTIVE_RTOL):
        differences.append(f"objective: {expected_objective} != {objective}")
    expected_values = investments_and_flow_sums(frozen_dir)
    actual_values = investments_and_flow_sums(scenario_dir)
    for name in expected_values:
        differences += find_differences(expected_values[name], actual_values[name], name)
    frozen_version = frozen["solver version"].item()
    version = solver_settings["solver version"]
    version_note = (
        f"\nThe frozen results were created with solver version {frozen_version}, the test uses "
        f"{version}, which may explain small differences."
        if version != frozen_version
        else ""
    )
    assert not differences, (
        f"{len(differences)} values differ from the frozen results "
        "(values are given as reference != created):\n" + "\n".join(differences) + version_note
    )
