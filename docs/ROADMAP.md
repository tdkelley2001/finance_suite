# MoneyLab research infrastructure roadmap

The merged economic architecture covers deterministic settlement, monthly paths,
portfolio policies, historical evidence and replay, empirical calibration and
fixed parameter research through M04D3. Existing application structures remain
reference material. New financial work starts from approved requirements.

| Simulation phase | Scope | State on this branch |
| --- | --- | --- |
| E1 | [Indexed execution and reference measurement](SIMULATION.md) | Implemented |
| E2 | [Outcome populations, retention and comparison](SIMULATION_OUTCOMES.md) | Implemented |
| E3 | [Sampling uncertainty and adaptive precision](SIMULATION_PRECISION.md) | Implemented |
| E4 | [Prepared execution, acceleration and parallel evaluation](SIMULATION_PERFORMANCE.md) | Implemented |
| E5 | [Policies, lifecycle, checkpointing and integration](SIMULATION_RUNS.md) | Implemented |

Branch status denotes implementation for review. Verify each predecessor actually
reaches main before retargeting the next review. Public assumptions, deployment,
product UI and distributed services are separate future decisions.
