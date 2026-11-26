"""Public projection of authoritative survival state, with no seed/RNG disclosure."""
from app.content import Catalog, RESOURCE_IDS, SECTORS
from app.economy.engine import FACTOR, INVENTORY_DENOMINATOR as Q, State, ceil_div, solve_flows, truncate
from app.weather.engine import forecast
from app.worlds.schemas import ForecastView, ResourceFlowView, SurvivalView


def survival_view(state: State, catalog: Catalog) -> SurvivalView:
    assert state.plan is not None
    plan = state.plan
    rates, _ = solve_flows(state, plan)
    resources = {}
    for resource in RESOURCE_IDS:
        produced = sum(outputs.get(resource, 0) for _, outputs in rates)
        consumed = sum(inputs.get(resource, 0) for inputs, _ in rates)
        consumed += sum(buffer.rate for buffer in plan.buffers.values() if buffer.resource == resource)
        net = produced - consumed
        resources[resource] = ResourceFlowView(
            gross_per_hour=produced // FACTOR, consumed_per_hour=consumed // FACTOR,
            net_per_hour=truncate(net, FACTOR), reserved=(state.total(resource) - state.stocks[resource]) // Q,
            total=state.total(resource) // Q,
            depletion_us=ceil_div(state.total(resource), -net) if net < 0 else None)
    sectors = dict.fromkeys(SECTORS, 0)
    sectors["construction"] = plan.workers["construction"]
    sectors["industry"] = sum(amount for key, amount in plan.workers.items() if key.startswith("training:"))
    for building in state.buildings:
        profile = catalog.buildings[building.kind].economy
        assert profile is not None
        sectors[profile.sector] += plan.workers[str(building.number)]
    return SurvivalView(
        simulated_us=state.time_us, region=state.region, temperature=plan.weather.temperature,
        weather=plan.weather.kind,
        forecast=[ForecastView(game_us=item.game_us, low=item.predicted_temperature - item.uncertainty,
                               high=item.predicted_temperature + item.uncertainty)
                  for item in forecast(state.seed, state.region, state.time_us)],
        morale=state.morale, stability=state.stability, setting=state.setting,
        effective_setting=plan.setting, automation=state.automation, emergency=plan.emergency,
        reserve_hours=state.reserve_hours, core_temperature_centi=plan.core_temperature,
        power_available=plan.power_available // FACTOR, power_demand=plan.power_demand // FACTOR,
        priorities=state.priorities, sector_workers=sectors, resources=resources)
