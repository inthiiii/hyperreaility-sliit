"""Gap 2 watch list view model and the sidebar warning."""
from types import SimpleNamespace

from project.core.planner import plan
from project.ui.watchlist import rows_for
from tests.core.test_priority_monitor import state_of, variant


def result_for(state):
    return SimpleNamespace(state=state, plan=plan(state))


def test_site_about_to_go_dark_without_help_is_flagged_at_risk():
    rows = rows_for(result_for(state_of(variant(battery_until=30, site='S04', escalation=False))))
    s04 = next(r for r in rows if r['site_id'] == 'S04')
    assert s04['at_risk'] and s04['scheduled_at_min'] is None and s04['severe_at_min'] == 30


def test_escalated_plan_serves_the_site_before_it_turns_severe_or_soon_after():
    calm = result_for(state_of(variant(battery_until=30, site='S04', escalation=False)))
    urgent = result_for(state_of(variant(battery_until=30, site='S04')))
    rows = rows_for(urgent, calm.plan)
    s04 = next(r for r in rows if r['site_id'] == 'S04')
    assert s04['tier'] == 'escalated' and s04['scheduled_at_min'] is not None
    assert s04['rank'] < s04['previous_rank']


def test_same_plan_shows_no_rank_change():
    urgent = result_for(state_of(variant(battery_until=30, site='S04')))
    assert all(r['previous_rank'] is None for r in rows_for(urgent, urgent.plan))
