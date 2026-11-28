"""Research support changes at actual collection/upgrade boundaries."""
from app.content import RESOURCE_IDS, load_catalog, scaled
from app.economy.timeline import WorkOrder
from app.outposts.engine import capacity
from app.outposts.operations import collect, upgrade
from app.research.support import advance_supported
from app.weather.engine import HOUR_US
from tests.test_research_support import states


def test_collection_restarts_supported_work_only_after_freeing_real_output_space():
    catalog = load_catalog('research-posts-1')
    state, post = states()
    definition = catalog.outposts.definitions['research']
    post.stocks['components'] = capacity(post, definition)
    jobs = [WorkOrder('study', 4, 'research_institute', 1, 1, 0, 2 * HOUR_US,
                      kind='research', technology='hydroponics')]
    arrival = HOUR_US // 4
    advance_supported(state, catalog, jobs, [post], arrival)
    assert state.research_support_permille == 0
    before = (jobs[0].remaining_work_us, jobs[0].work_residual)
    assert collect(post, catalog.outposts, 200, 1, 10000, list(RESOURCE_IDS)) == {'components': 10000}
    advance_supported(state, catalog, jobs, [post], arrival)
    assert state.research_support_permille > 0
    assert (jobs[0].remaining_work_us, jobs[0].work_residual) == before
    advance_supported(state, catalog, jobs, [post], arrival + 1000000)
    assert jobs[0].remaining_work_us < before[0] - 1000000
    assert state.time_us == post.time_us


def test_delivered_upgrade_changes_support_at_arrival_and_consumes_kit_once():
    catalog = load_catalog('research-posts-1')
    state, post = states()
    arrival = HOUR_US // 4
    advance_supported(state, catalog, [], [post], arrival)
    old = state.research_support_permille
    kit = {r: scaled(a * 1000, 2, 155) for r, a in catalog.outposts.definitions['research'].cost.items()}
    assert upgrade(post, catalog.outposts, 2, 2, kit)
    assert not any(kit.values())
    advance_supported(state, catalog, [], [post], arrival)
    assert state.research_support_permille > old
    assert post.level == 2 and post.time_us == state.time_us == arrival
    assert not upgrade(post, catalog.outposts, 2, 2, kit)
