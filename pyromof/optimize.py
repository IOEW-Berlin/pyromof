import os
import shutil
from pathlib import Path
from typing import Tuple

import pandas as pd
from oemof import solph
from oemof.network.graph import create_nx_graph
from pyomo.environ import Binary, Constraint, Set, Var
from typeguard import typechecked

from pyromof import helpers
from pyromof.paths import ROOT_PATH
from pyromof.postprocessing_functions import postprocessing
from pyromof.preprocessing_functions.preprocess import preprocess


@typechecked
def extract_components_and_buses_from_input_data(
    sinks: pd.DataFrame,
    sources: pd.DataFrame,
    converters: pd.DataFrame,
    storage: pd.DataFrame,
):
    """
    Takes the dfs from the input data sheets and the selected scenario and extracts
    (1) the components included in the scenario and (2) the buses which are connected
    to these components. The buses are returned as a dataframe with one column named
    "label" and the components are returned as a list.
    """

    # Create component list for the selected scenario
    components = (
        sinks["label"].tolist()
        + sources["label"].tolist()
        + converters["label"].tolist()
        + storage["label"].tolist()
    )

    # Create list of unique buses for the selected scenario
    buses = (
        sinks["bus_in"].tolist()
        + sources["bus_out"].tolist()
        + converters[
            [
                "bus_in_1",
                "bus_in_1_alternative",
                "bus_in_2",
                "bus_out_1",
                "bus_out_2",
                "bus_out_3",
            ]
        ]
        .stack()
        .tolist()
        + storage[["bus_in", "bus_out"]].stack().tolist()
    )
    # Filter unique values
    buses = set(buses)
    # Convert back to list
    buses = list(buses)
    # Convert to dataframe
    buses_df = pd.DataFrame(data={"label": buses})
    return buses_df, components


@typechecked
def create_energysystem(
    META_INFO,
    data: dict[str, pd.DataFrame],
    time,
    epcs: dict[str, float],
) -> Tuple[solph.EnergySystem, solph.Model]:

    profiles = data["profiles"]
    sinks = data["sinks"]
    sources = data["sources"]
    converters = data["converters"]
    storage = data["storage"]

    active_policies = (
        data["policies"]
        .loc[data["policies"]["activate"] == "x", ["policy", "value 1"]]
        .set_index("policy")["value 1"]
        .to_dict()
    )
    # Model definition
    es = solph.EnergySystem(timeindex=time)

    buses, components = extract_components_and_buses_from_input_data(
        sinks, sources, converters, storage
    )

    if "combustor" in components:
        if converters.loc[converters.label == "combustor", "investment"].item() is True:
            buses.loc[len(buses.index)] = ["b_combustor_cap"]

    # Create Bus objects from buses table

    print("Adding the following buses to the energy system:")
    print(buses.label.tolist())

    nodes = []
    busd = {}

    for i, b in buses.iterrows():
        bus = solph.Bus(label=b["label"])
        nodes.append(bus)
        busd[b["label"]] = bus
        es.add(bus)

    # Create other components
    print("Adding the following components to the energysystem ")
    print(components)

    def get_value_or_profile(row, column_name, profiles):
        value = row[column_name].item()
        return profiles[value] if isinstance(value, str) else value

    # SINKS
    if "biochar_market" in components:
        row = sinks.loc[sinks.label == "biochar_market", :]

        biochar_market = solph.components.Sink(
            label="biochar_market",
            inputs={
                busd[row.bus_in.item()]: solph.Flow(
                    variable_costs=row.variable_costs.item()
                ),
            },
        )
        es.add(biochar_market)

    if "co2_market" in components:
        row = sinks.loc[sinks.label == "co2_market", :]
        co2_market = solph.components.Sink(
            label="co2_market",
            inputs={
                busd[row.bus_in.item()]: solph.Flow(
                    # nominal_capacity=row.nominal_capacity.item(),
                    # min=row["min"].item(),
                    # max=row["max"].item(),
                    variable_costs=row.variable_costs.item(),
                )
            },
        )
        es.add(co2_market)

    if "electricity_grid" in components:
        row = sinks.loc[sinks.label == "electricity_grid", :]

        electricity_grid = solph.components.Sink(
            label="electricity_grid",
            inputs={
                busd[row.bus_in.item()]: solph.Flow(
                    nominal_capacity=row.nominal_capacity.item(),
                    variable_costs=get_value_or_profile(
                        row, "variable_costs", profiles
                    ),
                )
            },
        )
        es.add(electricity_grid)

    # Add a second electricity sink for subsidized remuneration if a such a policy is activated.
    # The sink is split into market remuneration and subsidized remuneration.
    # This is needed for the limitation of subsidized operation time or full load hours.
    if "sliding premium" in active_policies or "feed in tariff" in active_policies:
        row = sinks.loc[sinks.label == "electricity_grid", :]
        subsidy_specs = {
            "nominal_capacity": row.nominal_capacity.item(),
            "variable_costs": data["profiles"]["profile_electricity_grid_subsidy"],
        }

        if "limitation of subsidized operation time" in active_policies:
            subsidy_specs["nonconvex"] = solph.NonConvex()

        electricity_grid_subsidy = solph.components.Sink(
            label="electricity_grid_subsidy",
            inputs={busd[row.bus_in.item()]: solph.Flow(**subsidy_specs)},
        )
        es.add(electricity_grid_subsidy)

    if "heat_demand_mt" in components:
        row = sinks.loc[sinks.label == "heat_demand_mt", :]
        heat_demand_ht = solph.components.Sink(
            label="heat_demand_mt",
            inputs={
                busd[row.bus_in.item()]: solph.Flow(
                    nominal_capacity=row.nominal_capacity.item(),
                    min=get_value_or_profile(row, "min", profiles),
                    max=get_value_or_profile(row, "max", profiles),
                    variable_costs=get_value_or_profile(
                        row, "variable_costs", profiles
                    ),
                )
            },
        )
        es.add(heat_demand_ht)

    if "oil_market" in components:
        row = sinks.loc[sinks.label == "oil_market", :]
        oil_market = solph.components.Sink(
            label="oil_market",
            inputs={
                busd[row.bus_in.item()]: solph.Flow(
                    variable_costs=row.variable_costs.item(),
                )
            },
        )
        es.add(oil_market)

    if "h2_market" in components:
        row = sinks.loc[sinks.label == "h2_market", :]
        h2_market = solph.components.Sink(
            label="h2_market",
            inputs={
                busd[row.bus_in.item()]: solph.Flow(
                    variable_costs=row.variable_costs.item(),
                )
            },
        )
        es.add(h2_market)

    if "torch" in components:
        row = sinks.loc[sinks.label == "torch", :]
        torch = solph.components.Sink(
            label="torch",
            inputs={
                busd[row.bus_in.item()]: solph.Flow(
                    variable_costs=row.variable_costs.item(),
                )
            },
        )
        es.add(torch)

    if "heat_lt_excess" in components:
        row = sinks.loc[sinks.label == "heat_lt_excess", :]
        heat_lt_excess = solph.components.Sink(
            label="heat_lt_excess",
            inputs={
                busd[row.bus_in.item()]: solph.Flow(
                    variable_costs=row.variable_costs.item(),
                )
            },
        )
        es.add(heat_lt_excess)

    if "heat_ht_excess" in components:
        row = sinks.loc[sinks.label == "heat_ht_excess", :]
        heat_ht_excess = solph.components.Sink(
            label="heat_ht_excess",
            inputs={
                busd[row.bus_in.item()]: solph.Flow(
                    variable_costs=row.variable_costs.item(),
                )
            },
        )
        es.add(heat_ht_excess)

    # SOURCES
    for source_label in sources.label.tolist():
        row = sources.loc[sources.label == source_label, :]
        # An empty capacity means the source is unlimited
        capacity = row.nominal_capacity.item()
        source = solph.components.Source(
            label=source_label,
            outputs={
                busd[row.bus_out.item()]: solph.Flow(
                    nominal_capacity=None if pd.isna(capacity) else capacity,
                    variable_costs=get_value_or_profile(
                        row, "variable_costs", profiles
                    ),
                )
            },
        )
        es.add(source)

    # CONVERTERS

    if "orc" in components:
        row = converters.loc[converters.label == "orc"]
        if row.investment.item() is True:
            epc = epcs["orc"]
            orc = solph.components.Converter(
                label="orc",
                inputs={busd[row.bus_in_1.item()]: solph.Flow()},
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(
                        nominal_capacity=solph.Investment(
                            ep_costs=epc, minimum=row.minimum.item()
                        )
                    ),
                    busd[row.bus_out_2.item()]: solph.Flow(),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                    busd[row.bus_out_2.item()]: row.eff_out_2.item(),
                },
            )
        elif row.investment.item() is False:
            orc = solph.components.Converter(
                label="orc",
                inputs={busd[row.bus_in_1.item()]: solph.Flow()},
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(),
                    busd[row.bus_out_2.item()]: solph.Flow(),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                    busd[row.bus_out_2.item()]: row.eff_out_2.item(),
                },
            )
        es.add(orc)

    if "chp" in components:
        row = converters.loc[converters.label == "chp"]
        if row.investment.item() is True:
            epc = epcs["chp"]
            chp = solph.components.Converter(
                label="chp",
                inputs={busd[row.bus_in_1.item()]: solph.Flow()},
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(
                        nominal_capacity=solph.Investment(
                            ep_costs=epc, minimum=row.minimum.item()
                        ),
                    ),
                    busd[row.bus_out_2.item()]: solph.Flow(),
                    busd[row.bus_out_3.item()]: solph.Flow(),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                    busd[row.bus_out_2.item()]: row.eff_out_2.item(),
                    busd[row.bus_out_3.item()]: row.eff_out_3.item(),
                },
            )

        elif row.investment.item() is False:
            # Create chp for cold gas
            chp = solph.components.Converter(
                label="chp",
                inputs={busd[row.bus_in_1.item()]: solph.Flow()},
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(
                        nominal_capacity=row.nominal_capacity.item()
                    ),
                    busd[row.bus_out_2.item()]: solph.Flow(),
                    busd[row.bus_out_3.item()]: solph.Flow(),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                    busd[row.bus_out_2.item()]: row.eff_out_2.item(),
                    busd[row.bus_out_3.item()]: row.eff_out_3.item(),
                },
            )
        es.add(chp)

    if "power_to_heat" in components:
        row = converters.loc[converters.label == "power_to_heat"]
        if row.investment.item() is True:
            epc = epcs["power_to_heat"]
            power_to_heat = solph.components.Converter(
                label="power_to_heat",
                inputs={busd[row.bus_in_1.item()]: solph.Flow()},
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(
                        nominal_capacity=solph.Investment(
                            ep_costs=epc, minimum=row.minimum.item()
                        ),
                    ),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                },
            )
        elif row.investment.item() is False:
            power_to_heat = solph.components.Converter(
                label="power_to_heat",
                inputs={busd[row.bus_in_1.item()]: solph.Flow()},
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(
                        nominal_capacity=row.nominal_capacity.item()
                    ),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                },
            )
        es.add(power_to_heat)

    if "h2_filtration" in components:
        row = converters.loc[converters.label == "h2_filtration"]
        if row.investment.item() is True:
            epc = epcs["h2_filtration"]
            h2_filtration = solph.components.Converter(
                label="h2_filtration",
                inputs={busd[row.bus_in_1.item()]: solph.Flow()},
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(
                        nominal_capacity=solph.Investment(
                            ep_costs=epc, minimum=row.minimum.item()
                        ),
                    ),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                },
            )
        elif row.investment.item() is False:
            h2_filtration = solph.components.Converter(
                label="h2_filtration",
                inputs={busd[row.bus_in_1.item()]: solph.Flow()},
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(
                        nominal_capacity=row.nominal_capacity.item()
                    ),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                },
            )
        es.add(h2_filtration)

    if "pyrolysis" in components:
        row = converters.loc[converters.label == "pyrolysis"]
        # Empty eff_out_1_mod and eff_out_2_mod deactivate the pyrolysis_t_variator
        mod_columns = ["eff_out_1_mod", "eff_out_2_mod"]
        empty_mods = [col for col in mod_columns if pd.isna(row[col].item())]
        if len(empty_mods) == 1:
            raise ValueError(
                f"The pyrolysis has no value in the column {empty_mods[0]} of the sheet "
                "'converter'. Enter values in both eff_out_1_mod and eff_out_2_mod or leave "
                "both cells empty to deactivate the pyrolysis_t_variator."
            )
        if len(empty_mods) == 2:
            converters.loc[converters.label == "pyrolysis", mod_columns] = row[
                ["eff_out_1", "eff_out_2"]
            ].values
            row = converters.loc[converters.label == "pyrolysis"]
        if row.investment.item() is True:
            epc = epcs["pyrolysis"]
            pyrolysis = solph.components.Converter(
                label="pyrolysis",
                inputs={
                    busd[row.bus_in_1.item()]: solph.Flow(),
                    busd[row.bus_in_2.item()]: solph.Flow(),
                },
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(
                        min=row.min_load_share.item(),  # Minimal load
                        max=1,  # A maximum is required for linearization
                        # A positive gradient limit isn't possible in investment
                        # optimization.
                        nonconvex=solph.NonConvex(
                            # Startup_costs cannot be set in investment optimization
                            minimum_downtime=int(row.minimum_downtime.item()),
                            initial_status=row.initial_status.item(),
                            maximum_startups=row.maximum_startups.item(),
                        ),
                        nominal_capacity=solph.Investment(
                            ep_costs=epc,
                            minimum=row.minimum.item(),
                            maximum=row.maximum.item(),  # necessary for linearization
                        ),
                    ),
                    busd[row.bus_out_2.item()]: solph.Flow(),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_in_2.item()]: row.eff_in_2.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                    busd[row.bus_out_2.item()]: row.eff_out_2.item(),
                },
            )
        elif row.investment.item() is False:
            pyrolysis = solph.components.Converter(
                label="pyrolysis",
                inputs={
                    busd[row.bus_in_1.item()]: solph.Flow(),
                    busd[row.bus_in_2.item()]: solph.Flow(),
                },
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(
                        nominal_capacity=row.nominal_capacity.item(),
                        # No positive_gradient_limit here because it is
                        # set in the ramping constraint
                        min=row.min_load_share.item(),
                        max=1,
                        nonconvex=solph.NonConvex(
                            startup_costs=row.startup_costs.item(),
                            minimum_downtime=int(row.minimum_downtime.item()),
                            initial_status=row.initial_status.item(),
                            maximum_startups=row.maximum_startups.item(),
                        ),
                    ),
                    busd[row.bus_out_2.item()]: solph.Flow(),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_in_2.item()]: row.eff_in_2.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                    busd[row.bus_out_2.item()]: row.eff_out_2.item(),
                },
            )
        es.add(pyrolysis)

        # In order to simulate temperature variations, the following
        # component can be optionally used to convert some additional
        # biochar to syngas, according to the input data parameters
        # out_1_max_decrease and out_2_corresponding_increase.

        out_1_max_diff = row.eff_out_1.item() - row.eff_out_1_mod.item()
        if out_1_max_diff != 0:
            if out_1_max_diff > 0:
                pyrolysis_t_variator_params = {
                    "inputs": {busd[row.bus_out_1.item()]: solph.Flow()},
                    "outputs": {busd[row.bus_out_2.item()]: solph.Flow()},
                }
            elif out_1_max_diff < 0:
                pyrolysis_t_variator_params = {
                    "inputs": {busd[row.bus_out_2.item()]: solph.Flow()},
                    "outputs": {busd[row.bus_out_1.item()]: solph.Flow()},
                }

            pyrolysis_t_variator = solph.components.Converter(
                label="pyrolysis_t_variator",
                inputs=pyrolysis_t_variator_params["inputs"],
                outputs=pyrolysis_t_variator_params["outputs"],
                conversion_factors={
                    busd[row.bus_out_1.item()]: abs(
                        row.eff_out_1.item() - row.eff_out_1_mod.item()
                    ),
                    busd[row.bus_out_2.item()]: abs(
                        row.eff_out_2.item() - row.eff_out_2_mod.item()
                    ),
                },
            )
            es.add(pyrolysis_t_variator)
            print(
                "Added pyrolysis_t_variator to the energy system "
                "to simulate temperature variations."
            )

        if out_1_max_diff == 0:
            pass

    if "certificate_generator" in components:
        # Creates CO2 certificates for the biochar that remains after the pyrolysis_t_variator.
        # eff_out_2 is the amount of CO2 certificates per amount of biochar.
        row = converters.loc[converters.label == "certificate_generator"]
        certificate_generator = solph.components.Converter(
            label="certificate_generator",
            inputs={busd[row.bus_in_1.item()]: solph.Flow()},
            outputs={
                busd[row.bus_out_1.item()]: solph.Flow(),
                busd[row.bus_out_2.item()]: solph.Flow(),
            },
            conversion_factors={
                busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                busd[row.bus_out_2.item()]: row.eff_out_2.item(),
            },
        )
        es.add(certificate_generator)

    if "heat_exchanger_ht_mt" in components:
        row = converters.loc[converters.label == "heat_exchanger_ht_mt"]
        if row.investment.item() is True:
            epc = epcs["heat_exchanger_ht_mt"]
            heat_exchanger = solph.components.Converter(
                label="heat_exchanger_ht_mt",
                inputs={
                    busd[row.bus_in_1.item()]: solph.Flow(),
                },
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(
                        nominal_capacity=solph.Investment(ep_costs=epc)
                    ),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                },
            )
        elif row.investment.item() is False:
            heat_exchanger = solph.components.Converter(
                label="heat_exchanger_ht_mt",
                inputs={
                    busd[row.bus_in_1.item()]: solph.Flow(),
                },
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                },
            )
        es.add(heat_exchanger)

    # Converts medium temperature heat to low temperature heat for the biomass dryer
    if "heat_exchanger_mt_lt" in components:
        row = converters.loc[converters.label == "heat_exchanger_mt_lt"]
        if row.investment.item() is True:
            epc = epcs["heat_exchanger_mt_lt"]
            output_flow = solph.Flow(nominal_capacity=solph.Investment(ep_costs=epc))
        elif row.investment.item() is False:
            output_flow = solph.Flow()
        heat_exchanger_mt_lt = solph.components.Converter(
            label="heat_exchanger_mt_lt",
            inputs={
                busd[row.bus_in_1.item()]: solph.Flow(),
            },
            outputs={
                busd[row.bus_out_1.item()]: output_flow,
            },
            conversion_factors={
                busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                busd[row.bus_out_1.item()]: row.eff_out_1.item(),
            },
        )
        es.add(heat_exchanger_mt_lt)

    if "combustor" in components:
        row = converters.loc[converters.label == "combustor"]
        if row.investment.item() is True:
            epc = epcs["combustor"]
            combustor_hot = solph.components.Converter(
                label="combustor_hot",
                inputs={
                    busd[row.bus_in_1.item()]: solph.Flow(),
                },
                outputs={
                    busd["b_combustor_cap"]: solph.Flow(),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd["b_combustor_cap"]: row.eff_out_1.item(),
                },
            )
            combustor_cold = solph.components.Converter(
                label="combustor_cold",
                inputs={
                    busd[row.bus_in_1_alternative.item()]: solph.Flow(),
                },
                outputs={
                    busd["b_combustor_cap"]: solph.Flow(),
                },
                conversion_factors={
                    busd[row.bus_in_1_alternative.item()]: row.eff_in_1.item(),
                    busd["b_combustor_cap"]: row.eff_out_1.item(),
                },
            )
            # Create a virtual converter with investment that collects the first outputs
            # from combustor_hot and combustor_cold and converts them into the actual first output
            combustor_to_out1 = solph.components.Converter(
                label="combustor_to_out1",
                inputs={
                    busd["b_combustor_cap"]: solph.Flow(
                        nominal_capacity=solph.Investment(
                            ep_costs=epc, minimum=row.minimum.item()
                        ),
                    ),
                },
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(),
                },
                conversion_factors={
                    busd["b_combustor_cap"]: 1,
                    busd[row.bus_out_1.item()]: 1,
                },
            )
            es.add(combustor_hot, combustor_cold, combustor_to_out1)

        elif row.investment.item() is False:
            combustor_hot = solph.components.Converter(
                label="combustor_hot",
                inputs={
                    busd[row.bus_in_1.item()]: solph.Flow(),
                },
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                },
            )
            combustor_cold = solph.components.Converter(
                label="combustor_cold",
                inputs={
                    busd[row.bus_in_1_alternative.item()]: solph.Flow(),
                },
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                },
            )
            es.add(combustor_hot, combustor_cold)

    if "condensor" in components:
        row = converters.loc[converters.label == "condensor"]
        if row.investment.item() is True:
            epc = epcs["condensor"]
            condensor = solph.components.Converter(
                label="condensor",
                inputs={
                    busd[row.bus_in_1.item()]: solph.Flow(),
                },
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(
                        nominal_capacity=solph.Investment(
                            ep_costs=epc, minimum=row.minimum.item()
                        )
                    ),  # cold syngas
                    busd[row.bus_out_2.item()]: solph.Flow(),  # heat
                    busd[row.bus_out_3.item()]: solph.Flow(),  # oil
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                    busd[row.bus_out_2.item()]: row.eff_out_2.item(),
                    busd[row.bus_out_3.item()]: row.eff_out_3.item(),
                },
            )
        elif row.investment.item() is False:
            condensor = solph.components.Converter(
                label="condensor",
                inputs={
                    busd[row.bus_in_1.item()]: solph.Flow(),
                },
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(
                        nominal_capacity=row.nominal_capacity.item()
                    ),  # cold syngas
                    busd[row.bus_out_2.item()]: solph.Flow(),  # heat
                    busd[row.bus_out_3.item()]: solph.Flow(),  # oil
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                    busd[row.bus_out_2.item()]: row.eff_out_2.item(),
                    busd[row.bus_out_3.item()]: row.eff_out_3.item(),
                },
            )
        es.add(condensor)

    if "biomass_dryer" in components:
        row = converters.loc[converters.label == "biomass_dryer"]
        if row.investment.item() is False:
            biomass_dryer = solph.components.Converter(
                label="biomass_dryer",
                inputs={
                    busd[row.bus_in_1.item()]: solph.Flow(),
                    busd[row.bus_in_2.item()]: solph.Flow(),
                },
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_in_2.item()]: row.eff_in_2.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                },
            )
        if row.investment.item() is True:
            epc = epcs["biomass_dryer"]
            biomass_dryer = solph.components.Converter(
                label="biomass_dryer",
                inputs={
                    busd[row.bus_in_1.item()]: solph.Flow(),
                    busd[row.bus_in_2.item()]: solph.Flow(),
                },
                outputs={
                    busd[row.bus_out_1.item()]: solph.Flow(
                        nominal_capacity=solph.Investment(
                            ep_costs=epc, minimum=row.minimum.item()
                        )
                    ),
                },
                conversion_factors={
                    busd[row.bus_in_1.item()]: row.eff_in_1.item(),
                    busd[row.bus_in_2.item()]: row.eff_in_2.item(),
                    busd[row.bus_out_1.item()]: row.eff_out_1.item(),
                },
            )
        es.add(biomass_dryer)

    # STORAGE

    def instantiate_storage(row):

        if row.investment is True:
            label = row.label
            epc_nominal_storage_capacity = epcs[row.label]

            nominal_cap = solph.Investment(
                ep_costs=epc_nominal_storage_capacity, maximum=row.maximum
            )
            storage = solph.components.GenericStorage(
                label=label,
                inputs={
                    busd[row.bus_in]: solph.Flow(),
                },
                outputs={
                    busd[row.bus_out]: solph.Flow(),
                },
                loss_rate=row.loss_rate,
                initial_storage_level=row.initial_storage_level,
                inflow_conversion_factor=row.inflow_conversion_factor,
                outflow_conversion_factor=row.outflow_conversion_factor,
                nominal_capacity=nominal_cap,
            )
        elif row.investment is False:
            power_limit = row.charge_rate * row.nominal_storage_capacity
            storage = solph.components.GenericStorage(
                label=row.label,
                inputs={
                    busd[row.bus_in]: solph.Flow(nominal_capacity=power_limit),
                },
                outputs={
                    busd[row.bus_out]: solph.Flow(nominal_capacity=power_limit),
                },
                loss_rate=row.loss_rate,
                initial_storage_level=row.initial_storage_level,
                inflow_conversion_factor=row.inflow_conversion_factor,
                outflow_conversion_factor=row.outflow_conversion_factor,
                nominal_storage_capacity=row.nominal_storage_capacity,
            )
        es.add(storage)

    if not storage.empty:
        storage.apply(lambda row: instantiate_storage(row), axis=1).any()

    # Initialise the operational model
    om = solph.Model(es)

    print("The model has been constructed.")

    # Set flow boundaries for electricity grid and electricity grid subsidy sink
    if "electricity_grid" in components:
        row = sinks.loc[sinks.label == "electricity_grid", :]
        nominal_capacity = row.nominal_capacity.item()
        min_value = get_value_or_profile(row, "min", profiles)
        max_value = get_value_or_profile(row, "max", profiles)
        bus_elec = busd[row.bus_in.item()]

        # The subsidy sink only exists if sliding premium or feed in tariff is active
        export_components = [(bus_elec, electricity_grid)]
        if "sliding premium" in active_policies or "feed in tariff" in active_policies:
            export_components.append((bus_elec, electricity_grid_subsidy))

        solph.constraints.shared_limit(
            om,
            om.flow,
            "electricity_export_limit",
            components=export_components,
            weights=[1] * len(export_components),
        )
        # The limits are set per timestep, as min and max can be profiles
        min_sequence = solph.sequence(min_value)
        max_sequence = solph.sequence(max_value)
        for t in om.TIMESTEPS:
            om.electricity_export_limit[t].setlb(nominal_capacity * min_sequence[t])
            om.electricity_export_limit[t].setub(nominal_capacity * max_sequence[t])

        if "limitation of subsidized full load hours" in active_policies:
            full_load_hours_limit_percentage = float(
                active_policies["limitation of subsidized full load hours"]
            )
            full_load_hours_limit = (
                full_load_hours_limit_percentage / 100 * len(om.TIMESTEPS)
            )

            # The limit is based on the capacity of the chp or orc, depending on the active scenario
            generator_row = converters.loc[converters.label.isin(["chp", "orc"])]
            generator = es.groups[generator_row.label.item()]
            electricity_bus_out = busd[generator_row.bus_out_1.item()]

            def full_load_hours_constraint(om):
                subsidized_electricity = sum(
                    om.flow[busd[row.bus_in.item()], electricity_grid_subsidy, t]
                    for t in om.TIMESTEPS
                )

                if generator_row.investment.item() is True:
                    capacity = om.InvestmentFlowBlock.invest[
                        generator, electricity_bus_out, 0
                    ]
                elif generator_row.investment.item() is False:
                    capacity = generator_row.nominal_capacity.item()
                return subsidized_electricity <= full_load_hours_limit * capacity

            om.limit_subsidized_full_load_hours = Constraint(
                rule=full_load_hours_constraint
            )

        if "limitation of subsidized operation time" in active_policies:
            operation_time_limit_percentage = float(
                active_policies["limitation of subsidized operation time"]
            )
            operation_time_limit = (
                operation_time_limit_percentage / 100 * len(om.TIMESTEPS)
            )

            def operation_time_constraint(om):
                operation_time = sum(
                    om.NonConvexFlowBlock.status[
                        busd[row.bus_in.item()], electricity_grid_subsidy, t
                    ]
                    for t in om.TIMESTEPS
                )
                return operation_time <= operation_time_limit

            om.limit_subsidized_operation_time = Constraint(
                rule=operation_time_constraint
            )

    if "pyrolysis" in components:
        row = converters.loc[converters.label == "pyrolysis"]

        pyrolysis_component = pyrolysis
        bus_out_1 = busd[row.bus_out_1.item()]
        bus_out_2 = busd[row.bus_out_2.item()]

        out_1_max_diff = row.eff_out_1.item() - row.eff_out_1_mod.item()

        if out_1_max_diff != 0:

            def tradeoff_bounds(om, t):
                if out_1_max_diff > 0:
                    produced_out_1 = om.flow[pyrolysis_component, bus_out_1, t]
                    converted_out_1 = om.flow[bus_out_1, pyrolysis_t_variator, t]
                    return (
                        converted_out_1
                        <= abs(row.eff_out_1.item() - row.eff_out_1_mod.item())
                        * produced_out_1
                        / row.eff_out_1.item()
                    )
                elif out_1_max_diff < 0:
                    produced_out_2 = om.flow[pyrolysis_component, bus_out_2, t]
                    converted_out_2 = om.flow[bus_out_2, pyrolysis_t_variator, t]
                    return (
                        converted_out_2
                        <= abs(row.eff_out_2.item() - row.eff_out_2_mod.item())
                        * produced_out_2
                        / row.eff_out_2.item()
                    )

            om.tradeoff_constraint = Constraint(om.TIMESTEPS, rule=tradeoff_bounds)

        if row.investment.item() is False:
            print("Creating custom constraints for pyrolysis")

            def ramp_rule(om, t):
                """
                This constraint ensures that the ramping of the pyrolysis unit is limited according
                to the positive_gradient_limit parameter.
                The limitation is only enforced above the minimum load share to avoid conflicting
                constraints in the case positive_gradient_limit < minimum_load_share.
                The constraint is only active in dispatch mode to keep the optimization
                problem linear.
                """
                if t == om.TIMESTEPS.first():
                    return Constraint.Skip
                else:
                    out1 = om.flow[pyrolysis_component, bus_out_1, t]
                    out1_prev = om.flow[pyrolysis_component, bus_out_1, t - 1]

                    status_t = om.NonConvexFlowBlock.status[
                        pyrolysis_component, bus_out_1, t
                    ]
                    status_prev = om.NonConvexFlowBlock.status[
                        pyrolysis_component, bus_out_1, t - 1
                    ]

                    nominal_capacity = row.nominal_capacity.item()
                    min_load = row.min_load_share.item()
                    max_ramp = row.positive_gradient_limit.item()

                    return (
                        out1 - out1_prev
                    ) <= max_ramp * nominal_capacity + min_load * nominal_capacity * (
                        status_t - status_prev
                    )

            om.custom_ramp = Constraint(om.TIMESTEPS, rule=ramp_rule)

    if "high load time" in active_policies:
        generator_row = converters.loc[converters.label.isin(["chp", "orc"])]
        generator = es.groups[generator_row.label.item()]

        if generator_row.investment.item() is False:
            bus_out = busd[generator_row.bus_out_1.item()]
            capacity = generator_row.nominal_capacity.item()

            policy_row = data["policies"].loc[
                data["policies"]["policy"] == "high load time"
            ]
            min_load = float(policy_row["value 1"].values[0]) / 100
            min_load_time_percentage = float(policy_row["value 2"].values[0])
            min_load_time = min_load_time_percentage / 100 * len(om.TIMESTEPS)

            om.HIGH_LOAD_STATUS = Var(om.TIMESTEPS, within=Binary)

            def high_load_status_rule(om, t):
                return (
                    om.flow[generator, bus_out, t]
                    >= min_load * capacity * om.HIGH_LOAD_STATUS[t]
                )

            om.high_load_link = Constraint(om.TIMESTEPS, rule=high_load_status_rule)

            def high_load_time_rule(om):
                return (
                    sum(om.HIGH_LOAD_STATUS[t] for t in om.TIMESTEPS) >= min_load_time
                )

            om.minimum_load_constraint = Constraint(rule=high_load_time_rule)

    # Add active-flow-count-limit to avoid the use of storage to waste energy
    if not storage.empty:
        print("Creating flow count limits for storage")
        storage_components = []

        for _, row in storage.iterrows():
            label = row.label
            comp = next(n for n in es.nodes if n.label == label)
            storage_components.append(comp)

        om.STORAGES = Set(initialize=storage_components)
        om.storage_direction = Var(om.STORAGES, om.TIMESTEPS, within=Binary)
        M = 100000  # a safe but tight upper bound

        def make_limit_charge(bus_in, storage_comp):
            # Factory function to create a charge constraint for a specific storage's inflow
            def limit_charge(m, t):
                flow_in = m.flow[(bus_in, storage_comp), t]
                return flow_in <= M * m.storage_direction[storage_comp, t]

            return limit_charge

        def make_limit_discharge(storage_comp, bus_out):
            # Factory function to create a discharge constraint for a specific storage's outflow
            def limit_discharge(m, t):
                flow_out = m.flow[(storage_comp, bus_out), t]
                return flow_out <= M * (1 - m.storage_direction[storage_comp, t])

            return limit_discharge

        def limit_charge_discharge_rate(bus, comp, is_input, rate):
            # Factory function to create a charge/discharge rate constraint for a specific storage

            def limit_rate(m, t):
                flow = m.flow[(bus, comp), t] if is_input else m.flow[(comp, bus), t]
                return flow <= rate * m.GenericInvestmentStorageBlock.invest[comp, 0]

            return limit_rate

        for idx, (_, row) in enumerate(storage.iterrows()):
            label = row.label
            storage_component = next(n for n in es.nodes if n.label == label)
            bus_in = busd[row.bus_in]
            bus_out = busd[row.bus_out]

            # Apply constraints with unique names for each storage component
            setattr(
                om,
                f"flow_count_limit_charge_{idx}",
                Constraint(
                    om.TIMESTEPS, rule=make_limit_charge(bus_in, storage_component)
                ),
            )
            setattr(
                om,
                f"flow_count_limit_discharge_{idx}",
                Constraint(
                    om.TIMESTEPS, rule=make_limit_discharge(storage_component, bus_out)
                ),
            )
            if row.investment is True:
                charge_rate = row.charge_rate

                setattr(
                    om,
                    f"charge_rate_limit_{idx}",
                    Constraint(
                        om.TIMESTEPS,
                        rule=limit_charge_discharge_rate(
                            bus_in, storage_component, True, charge_rate
                        ),
                    ),
                )
                setattr(
                    om,
                    f"discharge_rate_limit_{idx}",
                    Constraint(
                        om.TIMESTEPS,
                        rule=limit_charge_discharge_rate(
                            bus_out, storage_component, False, charge_rate
                        ),
                    ),
                )

    # Store lp file
    file_path = os.path.join(META_INFO, "lp_file.lp")
    om.write(file_path, io_options={"symbolic_solver_labels": True})

    # Solve the system with error handling
    from pyomo.opt import SolverStatus, TerminationCondition

    print("Solving the model...")
    om.solve(
        solver="cbc",  # e.g. cbc, gurobi
        tee=True,
        # cmdline_options={"MIPGap":0.02, "MIPFocus": 1, "TimeLimit": 1800},
    )

    # Check solver status
    if (
        om.solver_results.Solver.Status == SolverStatus.warning
        or om.solver_results.Solver.termination_condition
        == TerminationCondition.infeasible
    ):
        print("\n=== MODEL IS INFEASIBLE ===")
        print(f"Solver Status: {om.solver_results.Solver.Status}")
        print(
            f"Termination Condition: {om.solver_results.Solver.termination_condition}"
        )

    elif om.solver_results.Solver.termination_condition == TerminationCondition.optimal:
        print("\n=== MODEL SOLVED SUCCESSFULLY ===")
    else:
        print("Model solving failed. Check the error above.")
        return es, om

    return es, om


def visualize_network_in_dash(es: solph.EnergySystem):
    if input("Visualize network in dash app? (yes/no) ") == "yes":
        from pyromof.visualize_network import make_network, shownetwork

        network = make_network(es)
        shownetwork(network)


@typechecked
def save_results(
    es: solph.EnergySystem,
    om: solph.Model,
    META_INFO: Path,
    DUMPING_SPACE: Path,
    scenario: str,
    time: pd.date_range,
    epcs: dict[str, float] | None = None,
):
    # Save model structure as a graph in the graphml format. Can be opened e.g. in Gephi.
    filename = os.path.join(META_INFO, "es_graph.graphml")
    create_nx_graph(es, filename=filename)

    es.params = solph.processing.parameter_as_dict(es)
    es.results["main"] = solph.processing.results(om)
    es.results["meta"] = solph.processing.meta_results(om)
    es.results["scenario"] = scenario

    flows = solph.processing.convert_keys_to_strings(om.flows)
    columns = [a for a, b in flows.items()]
    df = pd.DataFrame(columns=columns)
    for col in df.columns:
        series = list([b for a, b in flows.items() if a == col][0].variable_costs)
        df[col] = series[: len(time) - 1]
    variable_costs = helpers.convert_tuple_columnnames_to_strings(df)
    variable_costs.to_csv(
        os.path.join(DUMPING_SPACE, "variable_costs_from_model.csv"), sep=";"
    )

    if epcs is not None:
        epcs_df = pd.DataFrame(epcs.items(), columns=["object", "value"])
        epcs_df.to_csv(
            os.path.join(DUMPING_SPACE, "epcs_from_optimization.csv"), sep=";"
        )

    # dump the EnergySystem
    es.dump(dpath=DUMPING_SPACE, filename="es_dump.oemof")
    print("The results have been saved.")


def optimize():
    data, time, scenario, epcs = preprocess("input_data.xlsx")
    SCENARIO_PATH, META_INFO, DUMPING_SPACE = helpers.define_and_create_folders(
        ROOT_PATH, scenario
    )

    # Save current input data version in the scenario folder
    shutil.copy("input_data.xlsx", os.path.join(META_INFO, "input_data.xlsx"))

    es, om = create_energysystem(
        META_INFO=META_INFO,
        data=data,
        time=time,
        epcs=epcs,
    )

    visualize_network_in_dash(es)
    save_results(es, om, META_INFO, DUMPING_SPACE, scenario, time, epcs=epcs)

    # Dump results to CSV before further processing
    sequences, scalars, storage_contents, additional_columns = (
        postprocessing.convert_result_sequences_to_df(es.results["main"])
    )

    for df, filename in [
        (sequences, "sequences.csv"),
        (scalars, "scalars.csv"),
        (storage_contents, "storage_contents.csv"),
        (additional_columns, "additional_columns.csv"),
    ]:
        df.to_csv(os.path.join(DUMPING_SPACE, filename), sep=";")


if __name__ == "__main__":
    optimize()
