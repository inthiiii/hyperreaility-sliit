"""Gap 2 watch list: waiting areas, when they turn severe and when help is scheduled. Read-only."""
import streamlit as st

from project.core.priority_monitor import watch_list

TIERS = {'critical': 'Critical', 'escalated': 'Escalated', 'waiting': 'Waiting long', 'standard': 'Standard'}


def rows_for(result, previous_plan=None, committed=()):
    if result is None or result.plan is None:
        return []
    previous = previous_plan if previous_plan is not None and previous_plan.plan_id != result.plan.plan_id else None
    return watch_list(result.state, result.plan, previous, committed)


def committed_work(session):
    """Work already under way at the current checkpoint (continues under the earlier approval)."""
    return (getattr(session, 'continuation_context', None) or {}).get('committed_actions', [])


def _move(row):
    if row['rank'] is None:
        return 'under way'
    before, now = row['previous_rank'], row['rank']
    if before is None or before == now:
        return str(now)
    return f"{now} (↑ from {before})" if now < before else f"{now} (↓ from {before})"


def render_watch_list(result, previous_plan=None, committed=()):
    st.subheader('Watch list: areas waiting for help')
    st.caption('Re-checked whenever verified evidence changes. Only authoritative telemetry can escalate an area; '
               'free-text reports never move the queue. Weights come from the approved policy, never from a model.')
    rows = rows_for(result, previous_plan, committed)
    if not rows:
        st.caption('No area is waiting: every site is up on grid power.')
        return
    for row in rows:
        if row['at_risk']:
            st.warning(f"{row['site_id']} turns severe at minute {row['severe_at_min']} but help is scheduled "
                       f"{'at minute ' + str(row['scheduled_at_min']) if row['scheduled_at_min'] is not None else 'nowhere'}. "
                       + ('Already escalated in this plan.'
                          if row['tier'] == 'escalated' else 'Replan or escalate.'))
        elif row['tier'] == 'escalated':
            st.info(f"{row['site_id']} escalated: {' '.join(row['reasons'])}")
    st.dataframe([{
        'Rank': _move(row), 'Area': row['site_id'], 'Tier': TIERS[row['tier']],
        'Weight now': f"{row['weight_now']} (base {row['base_weight']})",
        'Waited (min)': row['waited_min'],
        'Turns severe at': 'already down' if row['severe_at_min'] == result.state.scenario.current_time_min
                           else row['severe_at_min'],
        'Help scheduled at': row['scheduled_at_min'] if row['scheduled_at_min'] is not None else 'not scheduled',
        'At risk': 'yes' if row['at_risk'] else '',
        'Why': ' '.join(row['reasons']), 'Evidence': ', '.join(row['evidence_ids']),
    } for row in rows], hide_index=True, width='stretch')
    if previous_plan is not None and any(r['previous_rank'] for r in rows):
        st.caption('Arrows compare with the plan before the latest replan.')
