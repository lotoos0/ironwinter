"""survival-1 fixed-point city simulation.

Inventory numerators use HOUR_US*FACTOR as a fixed denominator per milli-resource.
Rates are integer nano-milli-resources per simulation hour. All recipe inputs and
outputs share exactly the same factor. Only canonical hourly planning,
state changes and inventory boundaries change rates; read frequency cannot do so.
"""
from dataclasses import dataclass, field

from app.content import BuildingEconomy, Catalog, RESOURCE_IDS, SECTORS, scaled
from app.weather.engine import HOUR_US, Weather, weather_at

FACTOR = 1_000_000_000
INVENTORY_DENOMINATOR = HOUR_US * FACTOR


def ceil_div(value: int, divisor: int) -> int:
    return -(-value // divisor)


def truncate(value: int, divisor: int) -> int:
    return value // divisor if value >= 0 else -((-value) // divisor)


@dataclass
class Building:
    number: int
    kind: str
    level: int
    ring: int
    condition: int = 1000
    condition_accumulator: int = 0
    combat_residual: int = 0


@dataclass
class Buffer:
    resource: str
    rate: int
    remaining: int


@dataclass(frozen=True)
class Flow:
    identifier: str
    inputs: dict[str, int]
    outputs: dict[str, int]
    priority: int
    factor: int


@dataclass
class Plan:
    end_us: int
    weather: Weather
    emergency: bool
    coal_shortage: bool
    food_shortage: bool
    setting: int
    workers: dict[str, int]
    temperatures: dict[int, int]
    core_temperature: int
    buffers: dict[str, Buffer]
    flows: list[Flow]
    power_available: int
    power_demand: int
    coal_floor: int
    food_need: int
    capacities: dict[str, int]
    operating_factors: dict[int, int] = field(default_factory=dict)
    military_supply_permille: int = 1000


@dataclass
class State:
    time_us: int
    stocks: dict[str, int]
    buildings: list[Building]
    seed: int
    region: int
    speed: int = 1
    population: int = 100
    mobilized: int = 0
    morale: int = 1000
    stability: int = 1000
    setting: int = 1
    automation: bool = True
    reserve_hours: int = 24
    priorities: list[str] = field(default_factory=lambda: list(SECTORS))
    construction_jobs: int = 0
    plan: Plan | None = None
    low_limited: dict[str, bool] = field(default_factory=dict)
    high_limited: dict[str, bool] = field(default_factory=dict)
    morale_accumulator: int = 0
    stability_accumulator: int = 0
    population_accumulator: int = 0
    training_workers: dict[str, int] = field(default_factory=dict)
    military_food_per_hour: int = 0
    military_fuel_per_hour: int = 0
    researched: list[str] = field(default_factory=list)
    faction: str | None = None
    research_support_permille: int = 0
    commander_industry_permille: int = 0
    commander_research_permille: int = 0

    def total(self, resource: str) -> int:
        reserved = sum(buffer.remaining for buffer in self.plan.buffers.values()
                       if buffer.resource == resource) if self.plan else 0
        return self.stocks[resource] + reserved


@dataclass
class Trace:
    produced: dict[str, int] = field(default_factory=lambda: dict.fromkeys(RESOURCE_IDS, 0))
    consumed: dict[str, int] = field(default_factory=lambda: dict.fromkeys(RESOURCE_IDS, 0))
    # Integer balance-ledger changes, keyed by reason and resource.
    ledger: dict[tuple[str, str], int] = field(default_factory=dict)
    segments: int = 0
    hours: int = 0


def change_stock(state: State, resource: str, delta: int, reason: str, trace: Trace) -> None:
    before = state.stocks[resource] // INVENTORY_DENOMINATOR
    state.stocks[resource] += delta
    if state.stocks[resource] < 0:
        raise RuntimeError("Negative economy inventory")
    difference = state.stocks[resource] // INVENTORY_DENOMINATOR - before
    key = reason, resource
    trace.ledger[key] = trace.ledger.get(key, 0) + difference


def release_plan(state: State, trace: Trace) -> None:
    if state.plan:
        for buffer in state.plan.buffers.values():
            change_stock(state, buffer.resource, buffer.remaining, "utility_release", trace)
        state.plan = None


def profile(catalog: Catalog, building: Building) -> BuildingEconomy:
    economy = catalog.buildings[building.kind].economy
    if economy is None:
        raise ValueError("Building has no survival definition")
    return economy


def allocate_workers(state: State, catalog: Catalog, emergency: bool,
                     coal_shortage: bool, food_shortage: bool) -> dict[str, int]:
    rules = catalog.survival
    assert rules is not None
    available = max(0, state.population * rules.workforce_percent // 100 - state.mobilized)
    buildings = [b for b in state.buildings if b.level > 0]
    requests = {str(b.number): catalog.buildings[b.kind].workforce for b in buildings}
    sectors = {str(b.number): profile(catalog, b).sector for b in buildings}
    requests["construction"] = state.construction_jobs * catalog.construction.workers_per_job
    sectors["construction"] = "construction"
    for identifier, demand in state.training_workers.items():
        requests["training:" + identifier] = demand
        sectors["training:" + identifier] = "industry"
    assigned = dict.fromkeys(requests, 0)
    generator = next(b for b in buildings if b.kind == "generator")
    generator_key = str(generator.number)
    if state.stocks["coal"] > 0:
        assigned[generator_key] = min(available, requests[generator_key])
        available -= assigned[generator_key]
    else:
        requests[generator_key] = 0
    if emergency:
        essential = [str(b.number) for b in sorted(buildings, key=lambda b: b.number)
                     if (food_shortage and b.kind == "greenhouse")
                     or (coal_shortage and b.kind == "coal_mine")]
        # Bounded by building workforce requests, never by population or unit count.
        while available and any(assigned[key] < requests[key] for key in essential):
            for key in essential:
                if available and assigned[key] < requests[key]:
                    assigned[key] += 1
                    available -= 1
    ranks = {sector: index for index, sector in enumerate(state.priorities)}
    for key in sorted(requests, key=lambda key: (ranks[sectors[key]], key != generator_key, key)):
        take = min(available, requests[key] - assigned[key])
        assigned[key] += take
        available -= take
    return assigned


def make_plan(state: State, catalog: Catalog, trace: Trace) -> Plan:
    rules = catalog.survival
    if rules is None:
        raise ValueError("Survival catalog required")
    if (set(state.stocks) != set(RESOURCE_IDS) or set(state.priorities) != set(SECTORS)
            or len(state.priorities) != len(SECTORS)):
        raise ValueError("Invalid economy state/priorities")
    buildings = sorted((b for b in state.buildings if b.level > 0), key=lambda b: b.number)
    generator = next(b for b in buildings if b.kind == "generator")
    weather = weather_at(state.seed, state.region, state.time_us)
    end = (state.time_us // HOUR_US + 1) * HOUR_US
    remaining = end - state.time_us
    requested = min(state.setting, generator.level, 5)
    nominal = (rules.generator_coal_base * rules.generator_multipliers[requested - 1]
               * (50 + abs(weather.temperature)) + 25000) // 50000
    generator_reduction = (catalog.research.modifier(state.researched, "generator_coal_reduction_permille")
                           if catalog.research else 0)
    utility_reduction = (catalog.research.modifier(state.researched, "utility_coal_reduction_permille")
                         if catalog.research else 0)
    insulation_bonus = (catalog.research.modifier(state.researched, "insulation_centi")
                        if catalog.research else 0)
    faction = catalog.faction_profile(state.faction)
    insulation_bonus += faction.insulation_centi
    nominal = ceil_div(nominal * (1000 - generator_reduction), 1000)
    civilians = state.population - state.mobilized if catalog.military else state.population
    food_need = civilians * rules.food_per_person_hour
    coal_target = nominal * state.reserve_hours * state.speed * INVENTORY_DENOMINATOR
    food_target = food_need * state.reserve_hours * state.speed * INVENTORY_DENOMINATOR
    coal_shortage = state.automation and state.stocks["coal"] < coal_target
    food_shortage = state.automation and state.stocks["food"] < food_target
    emergency = coal_shortage or food_shortage
    workers = allocate_workers(state, catalog, emergency, coal_shortage, food_shortage)
    setting = 1 if coal_shortage else requested
    nominal = (rules.generator_coal_base * rules.generator_multipliers[setting - 1]
               * (50 + abs(weather.temperature)) + 25000) // 50000
    nominal = ceil_div(nominal * (1000 - generator_reduction), 1000)
    # Recompute the reserve target using the emergency setting, avoiding excess demand.
    coal_target = nominal * state.reserve_hours * state.speed * INVENTORY_DENOMINATOR
    buffers: dict[str, Buffer] = {}

    def reserve(identifier: str, resource: str, desired_rate: int) -> int:
        rate = max(0, min(desired_rate * FACTOR, state.stocks[resource] // remaining))
        quantity = rate * remaining
        change_stock(state, resource, -quantity, "utility_reservation", trace)
        buffers[identifier] = Buffer(resource, rate, quantity)
        return rate

    generator_need = catalog.buildings[generator.kind].workforce
    generator_factor = workers[str(generator.number)] * FACTOR // max(1, generator_need)
    fuel_rate = nominal * generator_factor // FACTOR * generator.condition // 1000
    if coal_shortage:
        fuel_rate = min(fuel_rate, max(nominal // 10,
            state.stocks["coal"] // (INVENTORY_DENOMINATOR * state.reserve_hours * state.speed)))
    generator_rate = reserve("generator", "coal", fuel_rate)
    heating_factor = min(FACTOR, generator_rate // max(1, nominal))
    food_rate = food_need
    if food_shortage:
        food_rate = min(food_need, max(food_need // 4,
            state.stocks["food"] // (INVENTORY_DENOMINATOR * state.reserve_hours * state.speed)))
    reserve("food", "food", food_rate)
    military_supply = 1000
    if catalog.military:
        # Civilians keep their emergency reserve; military readiness reflects
        # any unfilled army ration/fuel demand rather than creating supplies.
        surplus = max(0, state.stocks["food"] - max(0, food_target - buffers["food"].remaining))
        food_rate_military = min(state.military_food_per_hour, surplus // remaining // FACTOR)
        supplied_food = reserve("military_food", "food", food_rate_military)
        supplied_fuel = reserve("military_fuel", "fuel", state.military_fuel_per_hour)
        ratios = [1000]
        if state.military_food_per_hour:
            ratios.append(supplied_food * 1000 // (state.military_food_per_hour * FACTOR))
        if state.military_fuel_per_hour:
            ratios.append(supplied_fuel * 1000 // (state.military_fuel_per_hour * FACTOR))
        military_supply = min(ratios)
    power = rules.generator_power_supply * setting * heating_factor
    for building in buildings:
        economy = profile(catalog, building)
        if not economy.power_supply:
            continue
        factor = workers[str(building.number)] * FACTOR // max(1, catalog.buildings[building.kind].workforce)
        nominal_plant = ceil_div(scaled(economy.utility_coal_per_hour, building.level, 125)
                                 * (1000 - utility_reduction), 1000)
        desired = nominal_plant * factor // FACTOR
        desired = desired * building.condition // 1000
        if coal_shortage:
            desired = 0
        rate = reserve(f"power:{building.number}", "coal", desired)
        power += scaled(economy.power_supply, building.level, 125) * rate // max(1, nominal_plant)
    remaining_power = power
    power_factors: dict[int, int] = {}
    power_demand = 0
    ranks = {sector: index for index, sector in enumerate(state.priorities)}
    ordered = sorted(buildings, key=lambda b: (
        -1 if emergency and b.kind in {"coal_mine", "greenhouse"} else ranks[profile(catalog, b).sector], b.number))
    for building in ordered:
        economy = profile(catalog, building)
        need = catalog.buildings[building.kind].workforce
        work_factor = workers[str(building.number)] * FACTOR // need if need else FACTOR
        demand = economy.power_demand * building.level * work_factor
        allocation = min(remaining_power, demand)
        remaining_power -= allocation
        power_demand += demand
        power_factors[building.number] = allocation * FACTOR // demand if demand else FACTOR
    temperatures = {}
    operating_factors = {}
    flows = []
    for building in buildings:
        economy = profile(catalog, building)
        bonus = 0
        for station in buildings:
            station_economy = profile(catalog, station)
            if station.ring == building.ring and station_economy.heating_bonus_centi:
                factor = workers[str(station.number)] * FACTOR // max(1, catalog.buildings[station.kind].workforce)
                bonus += station_economy.heating_bonus_centi * station.level * factor // FACTOR * power_factors[station.number] // FACTOR
        temperature = (weather.temperature * 100 + rules.heating_per_setting_centi * setting * heating_factor // FACTOR
                       - rules.ring_loss_centi * (building.ring - 1)
                       + min(rules.maximum_local_heat_bonus_centi, bonus)
                       + economy.insulation_centi * building.level + insulation_bonus)
        temperatures[building.number] = temperature
        need = catalog.buildings[building.kind].workforce
        work_factor = workers[str(building.number)] * FACTOR // need if need else FACTOR
        heat_factor = min(FACTOR, max(economy.cold_floor_permille * FACTOR // 1000,
                                      (temperature + 4000) * FACTOR // 4000))
        electric_factor = max(power_factors[building.number], economy.power_floor_permille * FACTOR // 1000)
        factor = work_factor * heat_factor // FACTOR * electric_factor // FACTOR * building.condition // 1000
        operating_factors[building.number] = factor
        if not economy.recipe:
            continue
        inputs = {r: scaled(v, building.level, 125) for r, v in economy.recipe.inputs_per_hour.items()}
        outputs = {r: scaled(v, building.level, 125) for r, v in economy.recipe.outputs_per_hour.items()}
        if catalog.research is not None:
            civic_bonus = state.commander_industry_permille if economy.sector == "industry" else 0
            if type(civic_bonus) is not int or not 0 <= civic_bonus <= 200:
                raise ValueError("Invalid commander industrial output")
            outputs = {r: v * (1000 + min(700, catalog.research.output_bonus(state.researched, r)
                                          + faction.output_permille.get(r, 0) + civic_bonus)) // 1000
                       for r, v in outputs.items()}
        if building.kind == "command_center":
            outputs = {r: v * state.population // rules.tax_population_basis for r, v in outputs.items()}
        flows.append(Flow(str(building.number), inputs, outputs, ranks[economy.sector] * 100 + building.number, factor))
    insulation = max((profile(catalog, b).insulation_centi * b.level for b in buildings if b.kind == "housing"), default=0)
    core_temperature = temperatures[generator.number] + insulation
    if state.automation and rules.thermal_refuge_on_cold and core_temperature < 0:
        emergency = True
    if emergency:
        bonus = rules.emergency_shelter_centi * min(FACTOR, heating_factor * 10) // FACTOR
        if rules.emergency_refuge_target_centi is not None:
            bonus = min(bonus, max(0, rules.emergency_refuge_target_centi - core_temperature))
        core_temperature += bonus
    capacity = (catalog.base_capacity + sum(profile(catalog, b).storage_units * b.level for b in buildings)) * catalog.quantity_scale * INVENTORY_DENOMINATOR
    return Plan(end, weather, emergency, coal_shortage, food_shortage, setting, workers, temperatures,
                core_temperature, buffers, flows, power, power_demand,
                max(0, coal_target - buffers["generator"].remaining) if state.automation else 0,
                food_need, dict.fromkeys(RESOURCE_IDS, capacity), operating_factors, military_supply)


def ensure_plan(state: State, catalog: Catalog, trace: Trace) -> Plan:
    if state.plan is None:
        state.plan = make_plan(state, catalog, trace)
    return state.plan


def limits(state: State, plan: Plan) -> tuple[dict[str, int], dict[str, int]]:
    low = dict.fromkeys(RESOURCE_IDS, INVENTORY_DENOMINATOR)
    low["coal"] += plan.coal_floor
    high = {r: capacity - INVENTORY_DENOMINATOR for r, capacity in plan.capacities.items()}
    return low, high


def flow_rates(flow: Flow, factor: int) -> tuple[dict[str, int], dict[str, int]]:
    return ({r: value * factor for r, value in flow.inputs.items()},
            {r: value * factor for r, value in flow.outputs.items()})


def solve_flows(state: State, plan: Plan) -> tuple[list[tuple[dict[str, int], dict[str, int]]], dict[str, int]]:
    low, high = limits(state, plan)
    for resource, quantity in state.stocks.items():
        if state.low_limited.get(resource) and quantity >= low[resource] + 1000 * INVENTORY_DENOMINATOR:
            state.low_limited[resource] = False
        if state.high_limited.get(resource) and quantity <= high[resource] - 1000 * INVENTORY_DENOMINATOR:
            state.high_limited[resource] = False
        if quantity <= low[resource]:
            state.low_limited[resource] = True
        if quantity >= high[resource]:
            state.high_limited[resource] = True
    factors = [flow.factor if not ("coal" in flow.inputs and state.stocks["coal"] < low["coal"])
               else 0 for flow in plan.flows]
    # Factors only decrease; source/sink constraints cannot create inventory.
    for _ in range(256):
        rates = [flow_rates(flow, factor) for flow, factor in zip(plan.flows, factors, strict=True)]
        net = {r: sum(outputs.get(r, 0) - inputs.get(r, 0) for inputs, outputs in rates) for r in RESOURCE_IDS}
        changed = False
        for resource in RESOURCE_IDS:
            consume = state.low_limited.get(resource, False) and net[resource] < 0
            produce = state.high_limited.get(resource, False) and net[resource] > 0
            if not consume and not produce:
                continue
            excess = abs(net[resource])
            for index in sorted(range(len(plan.flows)), key=lambda i: (plan.flows[i].priority, plan.flows[i].identifier), reverse=True):
                coefficients = plan.flows[index].inputs if consume else plan.flows[index].outputs
                coefficient = coefficients.get(resource, 0)
                if not coefficient or not factors[index]:
                    continue
                old_rate = coefficient * factors[index]
                target_rate = max(0, old_rate - excess)
                new_factor = min(factors[index], target_rate // coefficient)
                removed = old_rate - coefficient * new_factor
                factors[index] = new_factor
                changed = changed or removed > 0
                excess -= removed
                if excess <= 0:
                    break
            if excess > 0:
                raise RuntimeError("Unsatisfiable economy boundary")
            # A changed flow can affect another resource. Recompute its net rather
            # than acting on a stale balance constraint from the earlier factor.
            if changed:
                break
        if not changed:
            return rates, net
    raise RuntimeError("Economy flow solver did not converge")


def next_boundary(state: State, plan: Plan, net: dict[str, int], target: int) -> int:
    duration = min(target, plan.end_us) - state.time_us
    low, high = limits(state, plan)
    for resource, rate in net.items():
        if abs(rate) >= INVENTORY_DENOMINATOR:
            raise ValueError("Rate exceeds survival-1 microsecond precision bound")
        quantity = state.stocks[resource]
        thresholds = []
        if rate < 0:
            if not state.low_limited.get(resource, False):
                thresholds.append(low[resource])
            if state.high_limited.get(resource, False):
                thresholds.append(high[resource] - 1000 * INVENTORY_DENOMINATOR)
            for threshold in thresholds:
                if quantity > threshold:
                    duration = min(duration, ceil_div(quantity - threshold, -rate))
        elif rate > 0:
            if not state.high_limited.get(resource, False):
                thresholds.append(high[resource])
            if state.low_limited.get(resource, False):
                thresholds.append(low[resource] + 1000 * INVENTORY_DENOMINATOR)
            if resource == "coal" and quantity < low[resource]:
                thresholds.append(low[resource])
            for threshold in thresholds:
                if quantity < threshold:
                    duration = min(duration, ceil_div(threshold - quantity, rate))
    if duration <= 0:
        raise RuntimeError("Non-advancing economy boundary")
    return duration


def accrue_health(state: State, catalog: Catalog, plan: Plan, duration: int) -> None:
    rules = catalog.survival
    assert rules is not None
    nutrition = plan.buffers["food"].rate // max(1, plan.food_need)
    healthy = plan.core_temperature >= 0 and nutrition >= FACTOR // 4
    morale_rate = (-2 if plan.emergency else 10) if healthy else -10
    state.morale_accumulator += morale_rate * duration
    state.stability_accumulator += (5 if healthy else -5) * duration
    population_rate = (rules.growth_people_milli_per_hour if healthy and nutrition >= FACTOR * 9 // 10
                       else 0 if healthy else -rules.loss_people_milli_per_hour)
    state.population_accumulator += population_rate * duration
    for building in state.buildings:
        temperature = plan.temperatures.get(building.number, 0)
        damage_rate = min(rules.cold_wear_cap, max(0, (-temperature - 2000) // 1000))
        building.condition_accumulator -= damage_rate * duration


def apply_health(state: State, catalog: Catalog, plan: Plan) -> None:
    rules = catalog.survival
    assert rules is not None
    morale = truncate(state.morale_accumulator, HOUR_US)
    state.morale_accumulator -= morale * HOUR_US
    floor = 700 if plan.core_temperature >= 0 and plan.emergency else 100
    state.morale = min(1000, max(min(state.morale, floor), state.morale + morale))
    stability = truncate(state.stability_accumulator, HOUR_US)
    state.stability_accumulator -= stability * HOUR_US
    state.stability = min(1000, max(100, state.stability + stability))
    people = truncate(state.population_accumulator, 1000 * HOUR_US)
    state.population_accumulator -= people * 1000 * HOUR_US
    capacity = rules.base_population_capacity + sum(profile(catalog, b).housing_capacity * b.level for b in state.buildings)
    minimum = rules.minimum_population + state.mobilized if catalog.military else rules.minimum_population
    capacity = max(capacity, minimum) if catalog.military else capacity
    state.population = min(capacity, max(min(state.population, minimum), state.population + people))
    for building in state.buildings:
        damage = truncate(building.condition_accumulator, HOUR_US)
        building.condition_accumulator -= damage * HOUR_US
        building.condition = max(min(building.condition, rules.minimum_condition), min(1000, building.condition + damage))


def advance(state: State, catalog: Catalog, target_us: int, *, max_segments: int = 100000) -> Trace:
    if (target_us < state.time_us or state.time_us < 0 or state.speed not in {1, 5, 10}
            or not 1 <= state.setting <= 5 or not 1 <= state.reserve_hours <= 72
            or not 0 <= state.mobilized <= state.population or max_segments < 1
            or state.military_food_per_hour < 0 or state.military_fuel_per_hour < 0
            or any(not 1 <= request <= 20 for request in state.training_workers.values())
            or len(state.buildings) > 12 or len({b.number for b in state.buildings}) != len(state.buildings)
            or any(not 0 <= b.number < 12 or not 0 <= b.level <= 20 or not 1 <= b.ring <= 3
                   or not 0 <= b.condition <= 1000 for b in state.buildings)
            or any(not 0 <= b.combat_residual < FACTOR or b.condition == 0 and b.combat_residual != 0 for b in state.buildings)
            or any(quantity < 0 for quantity in state.stocks.values())):
        raise ValueError("Invalid simulation time/speed")
    trace = Trace()
    ensure_plan(state, catalog, trace)
    while state.time_us < target_us:
        plan = ensure_plan(state, catalog, trace)
        rates, net = solve_flows(state, plan)
        duration = next_boundary(state, plan, net, target_us)
        for resource in RESOURCE_IDS:
            produced = sum(outputs.get(resource, 0) for _, outputs in rates) * duration
            consumed = sum(inputs.get(resource, 0) for inputs, _ in rates) * duration
            change_stock(state, resource, produced, "production", trace)
            change_stock(state, resource, -consumed, "production_inputs", trace)
            trace.produced[resource] += produced
            trace.consumed[resource] += consumed
            if state.stocks[resource] > plan.capacities[resource]:
                raise RuntimeError("Economy storage overflow")
        for buffer in plan.buffers.values():
            consumed = buffer.rate * duration
            buffer.remaining -= consumed
            if buffer.remaining < 0:
                raise RuntimeError("Utility reservation exhausted early")
            trace.consumed[buffer.resource] += consumed
        accrue_health(state, catalog, plan, duration)
        state.time_us += duration
        trace.segments += 1
        if state.time_us == plan.end_us:
            apply_health(state, catalog, plan)
            release_plan(state, trace)
            trace.hours += 1
        if trace.segments >= max_segments and state.time_us < target_us:
            break
    solve_flows(state, ensure_plan(state, catalog, trace))
    return trace
