import os
import textwrap

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from oemof.solph import EnergySystem
from plotly.subplots import make_subplots

from pyromof import helpers
from pyromof.paths import (
    scenario_dumping_space_path,
    scenario_meta_info_path,
    scenario_results_path,
)
from pyromof.postprocessing_functions.postprocessing import merge_duplicate_flows_at_buses


def read_units_of_buses(input_data_path):
    """
    Reads the unit of each bus from the converters sheet of the input data.
    The unit of a bus is given in the column to the right of the bus column.
    """
    converters = pd.read_excel(input_data_path, sheet_name="converters")
    columns = list(converters.columns)
    units = {}
    for col in [c for c in columns if c.startswith(("bus_in", "bus_out"))]:
        unit_col = columns[columns.index(col) + 1]
        for bus, unit in converters[[col, unit_col]].dropna(subset=[col]).values:
            if units.setdefault(bus, unit) != unit:
                raise ValueError(f"The bus {bus} has different units in the input data.")
    return units


def prepare_amount_sequences_for_plotting(RESULTS, units):
    """
    Reads the csv file with the sequences from the optimization results and splits it into
    2 according to the unit of the flows.
    """
    amount_sequences = pd.read_csv(
        os.path.join(RESULTS, "sequences.csv"),
        sep=";",
        index_col=0,
        parse_dates=True,
    )
    # Equal flows of buses with one inflow and one outflow are plotted as one line
    amount_sequences = merge_duplicate_flows_at_buses(amount_sequences, units.keys())
    # Flows that are 0 in all timesteps are not plotted
    amount_sequences = amount_sequences.loc[:, amount_sequences.fillna(0).abs().gt(1e-9).any()]

    sequences_in_kg = pd.DataFrame(index=amount_sequences.index)
    sequences_in_kWh = pd.DataFrame(index=amount_sequences.index)
    for flow in amount_sequences.columns:
        bus = helpers.filter_bus_in_string(flow)
        if bus not in units.keys():
            print(
                "The unit for "
                + flow
                + " is not defined. Therefore it will not be plotted in "
                + "the amount sequences."
            )
        elif units[bus] == "kg":
            sequences_in_kg[flow] = amount_sequences[flow]
        elif units[bus] == "kWh":
            sequences_in_kWh[flow] = amount_sequences[flow]
        else:
            print(
                "The unit for "
                + flow
                + " is neither kg nor kWh. Therefore it will not be plotted "
                + "in the amount sequences."
            )
    return sequences_in_kg, sequences_in_kWh


def plot_amount_sequences(sequences_in_kg, sequences_in_kWh, scenario, RESULTS):
    """
    Takes two dataframes, one with flow sequences in tonnes and one in kWh,
    and plots them as line plots one below the other.
    """
    fig = make_subplots(rows=2, cols=1)
    # Each subplot has its own colors and its own legend
    colors_kg = px.colors.qualitative.Plotly
    colors_kWh = px.colors.qualitative.Dark24

    for i, col in enumerate(sequences_in_kg.columns):
        fig.add_trace(
            go.Scatter(
                x=sequences_in_kg.index,
                y=sequences_in_kg[col],
                mode="lines",
                line=dict(dash="solid", color=colors_kg[i % len(colors_kg)]),
                name=col,
                legend="legend",
            ),
            row=1,
            col=1,
        )
    for i, col in enumerate(sequences_in_kWh.columns):
        fig.add_trace(
            go.Scatter(
                x=sequences_in_kWh.index,
                y=sequences_in_kWh[col],
                mode="lines",
                line=dict(dash="solid", color=colors_kWh[i % len(colors_kWh)]),
                name=col,
                legend="legend2",
            ),
            row=2,
            col=1,
        )

    fig.update_yaxes(title_text="kg/hour", row=1)
    fig.update_yaxes(title_text="kWh/hour", row=2)
    fig.update_layout(
        font_size=18,
        hoverlabel_namelength=-1,
        # One legend per subplot; a double click on its title hides or shows all its lines
        # The legends have a smaller font, so the long lists of flows fit next to the subplots.
        # They start a bit further right, so they do not cover the last date of the x-axis
        legend=dict(
            title_text="kg/hour",
            x=1.04,
            y=1,
            yanchor="top",
            titledoubleclick="toggle",
            font_size=15,
        ),
        legend2=dict(
            title_text="kWh/hour",
            x=1.04,
            y=0.425,
            yanchor="top",
            titledoubleclick="toggle",
            font_size=15,
        ),
    )
    fig.write_html(os.path.join(RESULTS, "amount_sequences_{}.html".format(scenario)))


def prepare_cost_sequences_for_plotting(RESULTS):
    """
    Reads the csv files of time-variable cost data, selects the columns
    that contain non-0 data and stores them in
    a dictionary of dataframes, sorted by the cost type (e.g. variable costs, start-up costs)
    """
    # Create a dictionary to hold the dataframes:
    df_dict = {}
    varcosts = pd.read_csv(
        os.path.join(RESULTS, "effective_variable_costs.csv"),
        sep=";",
        index_col=0,
        parse_dates=True,
    )
    # Remove all columns where all values are 0
    varcosts = varcosts.loc[:, varcosts.any()]
    varcosts = varcosts * -1
    df_dict["variable costs"] = varcosts
    # When more types of variable costs occur, the code for converting
    # them in dfs ready for plotting should be added here:
    return df_dict


def plot_cost_sequences(df_dict, scenario, RESULTS):
    """
    Takes a dictionary of dataframes and plots them, each with a different line style.
    """
    dashtypes = [
        "solid",
        "dot",
        "dash",
        "longdash",
        "dashdot",
        "longdashdot",
    ]  # also possible: dash length list
    fig = go.Figure()
    dashtypenumber = 0
    for df in df_dict.values():
        # Loop df columns and plot columns to the figure
        for col in df.columns:
            fig.add_trace(
                go.Scatter(
                    x=df.index,
                    y=df[col],
                    mode="lines",
                    line=dict(dash=dashtypes[dashtypenumber]),  # dash='dash'
                    name=col,
                )
            )
        dashtypenumber = dashtypenumber + 1
    fig.update_layout(font_size=18, yaxis=dict(title="Euros/hour"))
    fig.write_html(os.path.join(RESULTS, "cost_sequences_{}.html".format(scenario)))


def plot_cost_scalars(scalcosts, scenario, RESULTS):
    total = scalcosts[scenario].sum()
    # Items without costs are not shown in the plot
    scalcosts = scalcosts[scalcosts[scenario].fillna(0).abs() > 1e-9]
    # Long labels are wrapped into several lines, so they can be written horizontally
    scalcosts = scalcosts.assign(
        type=scalcosts["type"].map(lambda label: "<br>".join(textwrap.wrap(label, 20)))
    )

    fig = px.bar(scalcosts, x="type", y=scenario, color="variable", barmode="stack")

    # Add point for total
    fig.add_trace(
        go.Scatter(
            x=["total"],
            y=[total],
            mode="markers",
            marker_symbol="diamond",
            marker_color="black",
            marker=dict(size=15),
            hoverinfo="text+y",
            text=["Sum of cash flow and epc"],
            name="Total",
        )
    )

    # Plot negative values below the x-axis
    fig.update_layout(font_size=18, barmode="relative", xaxis_tickangle=0)
    # Save plot as html
    fig.write_html(os.path.join(RESULTS, "cost_scalars_{}.html".format(scenario)))


def plot_storage_content(storage_content, scenario, RESULTS):
    # Creates a line plot with the storage content over time for each storage type
    fig = go.Figure()
    for col in storage_content.columns:
        fig.add_trace(
            go.Scatter(
                x=storage_content.index,
                y=storage_content[col],
                mode="lines",
                line=dict(dash="solid"),
                name=col,
            )
        )
    fig.update_layout(font_size=18)
    fig.write_html(os.path.join(RESULTS, "storage_content_{}.html".format(scenario)))


def plot_demand_and_revenue_for_elec_and_heat(profiles, sinks, scenario, RESULTS):
    # Creates a line plot with the electricity price and the heat demand over time
    # The column variable_costs holds either the name of a profile or a fixed value.
    market_price = sinks.loc["electricity_grid", "variable_costs"]
    market_price = profiles[market_price] if isinstance(market_price, str) else market_price
    # The heat demand is limited by the max value of the heat sink, as in the model.
    # The column max holds either the name of a profile or a fixed value.
    heat_sink = sinks.loc["heat_demand_mt"]
    heat_max = heat_sink["max"]
    heat_max = profiles[heat_max] if isinstance(heat_max, str) else heat_max
    heat_demand_max = heat_max * heat_sink["nominal_capacity"]
    fig = make_subplots(rows=2, cols=1)

    fig.add_trace(
        go.Scatter(
            x=profiles.index,
            y=pd.Series(market_price, index=profiles.index) * -1,
            mode="lines",
            line=dict(dash="solid"),
            name="Electricity price (market)",
        ),
        row=1,
        col=1,
    )
    # The profile exists if the sliding premium or the feed in tariff is active
    if "profile_electricity_grid_subsidy" in profiles.columns:
        fig.add_trace(
            go.Scatter(
                x=profiles.index,
                y=profiles["profile_electricity_grid_subsidy"] * -1,
                mode="lines",
                line=dict(dash="solid"),
                name="Electricity price with subsidy",
            ),
            row=1,
            col=1,
        )
    fig.add_trace(
        go.Scatter(
            x=profiles.index,
            y=pd.Series(heat_demand_max, index=profiles.index),
            mode="lines",
            line=dict(dash="solid"),
            name="Heat demand",
        ),
        row=2,
        col=1,
    )

    fig.update_yaxes(title_text="EUR/kWh", row=1)
    fig.update_yaxes(title_text="kWh/hour", row=2)
    fig.update_layout(font_size=18, hoverlabel_namelength=-1)
    fig.write_html(os.path.join(RESULTS, "demand_and_revenue_{}.html".format(scenario)))


def plot(scenario, RESULTS):
    df_dict = prepare_cost_sequences_for_plotting(RESULTS)
    plot_cost_sequences(df_dict, scenario, RESULTS)
    scalcosts = helpers.prepare_cost_scalars_for_plotting(RESULTS, "scalar_results.csv", scenario)
    plot_cost_scalars(scalcosts, scenario, RESULTS)
    meta_info_dir = scenario_meta_info_path(scenario)
    input_data_path = meta_info_dir / "input_preprocessed" / "input_data_with_applied_policies.xlsx"
    units = read_units_of_buses(input_data_path)
    sequences_in_kg, sequences_in_kWh = prepare_amount_sequences_for_plotting(RESULTS, units)
    plot_amount_sequences(sequences_in_kg, sequences_in_kWh, scenario, RESULTS)
    storage_contents = pd.read_csv(
        os.path.join(RESULTS, "storage_contents.csv"),
        sep=";",
        index_col=0,
        parse_dates=True,
    )
    plot_storage_content(storage_contents, scenario, RESULTS)
    profiles = pd.read_excel(input_data_path, sheet_name="profiles", index_col=0, parse_dates=True)
    # The profiles are saved for the whole year, only the optimized time period is plotted
    profiles = profiles[profiles.index.isin(storage_contents.index)]
    sinks = pd.read_excel(input_data_path, sheet_name="sinks", index_col=0)
    plot_demand_and_revenue_for_elec_and_heat(profiles, sinks, scenario, RESULTS)


def plot_sequences_and_scalars():
    general = pd.read_excel("input_data.xlsx", sheet_name="general")
    scenario = general.loc[general["label"] == "scenario", "value"].item()

    RESULTS = scenario_results_path(scenario)
    DUMPING_SPACE = scenario_dumping_space_path(scenario)

    es = EnergySystem()
    es.restore(DUMPING_SPACE, "es_dump.oemof")
    scenario = helpers.retrieve_scenario_from_results(es)
    plot(scenario, RESULTS)


if __name__ == "__main__":
    plot_sequences_and_scalars()
