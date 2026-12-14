# Coverage of the golden master test

The golden master test only checks the components and policies that are active in the golden
input files. A passing test says nothing about the rest.

Update this file when a golden input file changes. When a new component or policy is added to
pyromof, activate it in a golden input file and run `generate_frozen.py` again, otherwise the
test does not cover it.

## Golden input files

| | golden_input_data_1 | golden_input_data_2 |
|---|---|---|
| Scenario | PyGas_CHP | Py_ORC |
| Period | 2025-01-13 to 2025-01-20 (winter week) | 2025-05-12 to 2025-05-19 (spring week) |
| Mode | mainly investment | mainly dispatch, only storages are invested |
| Policies | 4 active | none |

## Components

x = active with investment, d = active with fixed capacity (dispatch), - = not active

| Component | Sheet | golden_input_data_1 | golden_input_data_2 |
|---|---|---|---|
| biochar_market | sink | x | x |
| co2_market | sink | x | x |
| heat_demand_mt | sink | x | x |
| electricity_grid | sink | x | x |
| h2_market | sink | x | - |
| torch | sink | x | - |
| oil_market | sink | - | x |
| heat_lt_excess | sink | x | x |
| heat_ht_excess | sink | x | x |
| biomass | source | x | x |
| heat_source | source | - | x |
| biomass_dryer | converter | x | d |
| pyrolysis | converter | d | d |
| certificate_generator | converter | d | d |
| condensor | converter | x (no costs, not compared) | d |
| chp | converter | x | - |
| power_to_heat | converter | x | - |
| combustor | converter | - | d |
| heat_exchanger | converter | - | d |
| orc | converter | - | d |
| h2_filtration | converter | - | - |
| syngas_storage | storage | x | x |
| heat_storage | storage | x | x |
| electricity_storage | storage | x | x |
| h2_storage | storage | - | - |

Sinks and sources have no investment, x only means active.

## Policies

| Policy | golden_input_data_1 | golden_input_data_2 |
|---|---|---|
| subsidy for electricity storage: lump sum | x | - |
| sliding premium | x | - |
| flexibility bonus | x | - |
| limitation of subsidized full load hours | x | - |
| all other policies | - | - |

## Not covered

- Components: h2_filtration, h2_storage
- Components of newer branches: biomass_storage, heat_exchanger_ht_mt (renamed heat_exchanger),
  heat_exchanger_mt_lt
- Policies: subsidies for pyrolysis, heat, hydrogen and syngas storage, capex share subsidies,
  feed in tariff, high load time, limitation of subsidized operation time
- Investment of the ORC and dispatch of the CHP
