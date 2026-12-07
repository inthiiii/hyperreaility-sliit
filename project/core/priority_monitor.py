"""Gap 2 Live Priority Monitor: deterministic, policy-driven escalation of waiting areas.

Reads only the visible verified state and the approved policy. No model sets a weight or a rank:
the monitor applies the manager-approved escalation table, CP-SAT schedules and the validator
re-checks. Escalation trusts only structured telemetry cited from an authoritative report, so
free-text reports ("URGENT", complaints, rumours) can never move an area up the queue.
"""
from __future__ import annotations

from .state import AUTHORITY


def _site(scenario, site_id):
    return next(s for s in scenario.sites if s.site_id == site_id)


def backup_powered(site, minute) -> bool:
    """A battery keeps the site powered strictly before its reported end minute."""
    return site.backup_until_min is not None and minute < site.backup_until_min


def escalated(state, site_id) -> bool:
    """Battery ends within the policy window, cited from authoritative telemetry, with no grid."""
    s = state.scenario
    rule = s.policy.escalation
    site = _site(s, site_id)
    if rule is None or site.backup_until_min is None:
        return False
    if state.resolved_observations.sites[site_id].grid_power_ok is True:
        return False
    report = next((r for r in s.reports if r.report_id == site.backup_evidence_id), None)
    if report is None or report.source_type not in AUTHORITY:
        return False
    return site.backup_until_min - s.current_time_min <= rule.escalate_within_min


def _down_since(state, site_id):
    """Incident minute from which the site's area counts as waiting (battery sites: when it runs out)."""
    site = _site(state.scenario, site_id)
    if site.backup_until_min is not None and state.resolved_observations.sites[site_id].grid_power_ok is not True:
        return site.backup_until_min
    return 0


def waiting_extra(service, state, minute) -> int:
    """Waiting-time factor for the watch list only. It is deliberately NOT a scheduling weight:
    a weight that rises with clock time makes later minutes worth more, so CP-SAT would delay
    fuel-limited generators to cover them. We measured that on DEMO-005 and removed it."""
    rule = state.scenario.policy.escalation
    if rule is None or service.critical:
        return 0
    extra = 0
    for after, add in rule.wait_steps:
        if minute - _down_since(state, service.site_id) >= after:
            extra = add
    return extra


def effective_weight(service, state, minute) -> int:
    """Per-minute scheduling weight. Constant over time; equals the base weight without a policy.
    `minute` is kept so the contract can later take time-aware rules that do not reward delay."""
    s = state.scenario
    if s.policy.escalation is None or service.critical or not escalated(state, service.site_id):
        return service.weight
    return s.policy.critical_weight - 1


def _site_ok_now(state, site_id) -> bool:
    s = state.scenario
    obs = state.resolved_observations
    link = next(l for l in s.links if l.child == site_id)
    site = _site(s, site_id)
    power = obs.sites[site_id].grid_power_ok is True or backup_powered(site, s.current_time_min) or any(
        a.site_id == site_id and a.expires_at_min > s.current_time_min for a in s.active_generators)
    return obs.sites[site_id].equipment_ok is True and obs.links[link.link_id] is True and power


def _scheduled(plan, state, site_id):
    """Minute the plan finishes the last job at this site, or None if nothing is scheduled there."""
    if plan is None:
        return None
    ends = [a.work_end_min for a in plan.actions
            if a.target_id == site_id or (a.kind == 'link_repair' and
                any(l.link_id == a.target_id and l.child == site_id for l in state.scenario.links))]
    return max(ends) if ends else None


def _ranks(rows, key):
    order = sorted(rows, key=lambda r: (r[key] is None, r[key] if r[key] is not None else 0,
                                        -r['weight_now'], r['site_id']))
    return {r['site_id']: i + 1 for i, r in enumerate(order)}


def watch_list(state, plan, previous_plan=None) -> list[dict]:
    """One row per waiting area (down now, or up only on battery), ranked by when help arrives."""
    s = state.scenario
    now = s.current_time_min
    obs = state.resolved_observations
    rows = []
    for site in s.sites:
        services = [v for v in s.services if v.site_id == site.site_id]
        if not services:
            continue
        on_battery = site.backup_until_min is not None and obs.sites[site.site_id].grid_power_ok is not True
        ok = _site_ok_now(state, site.site_id)
        if ok and not on_battery:
            continue
        critical = any(v.critical for v in services)
        weight_now = max(effective_weight(v, state, now) for v in services)
        base = max(v.weight for v in services)
        waiting = max(waiting_extra(v, state, now) for v in services)
        severe_at = site.backup_until_min if (on_battery and ok) else now
        scheduled = _scheduled(plan, state, site.site_id)
        reasons, evidence = [], []
        if critical:
            tier = 'critical'
            reasons.append('Carries a critical service (approved policy).')
        elif escalated(state, site.site_id):
            tier = 'escalated'
            reasons.append(f'Battery ends at minute {site.backup_until_min}, within '
                           f'{s.policy.escalation.escalate_within_min} min (authoritative telemetry).')
            evidence.append(site.backup_evidence_id)
        elif waiting:
            tier = 'waiting'
            reasons.append(f'Down for {now - _down_since(state, site.site_id)} min (waiting factor +{waiting}; '
                           'shown for review, not used as a scheduling weight).')
        else:
            tier = 'standard'
        if on_battery and not escalated(state, site.site_id):
            reasons.append(f'On battery until minute {site.backup_until_min}.')
            evidence.append(site.backup_evidence_id)
        if s.policy.escalation:
            evidence.append(s.policy.escalation.evidence_id)
        at_risk = severe_at is not None and severe_at > now and (scheduled is None or scheduled > severe_at)
        if at_risk:
            reasons.append(f'Help is scheduled after it turns severe ({scheduled if scheduled is not None else "not scheduled"} > {severe_at}).')
        rows.append({'site_id': site.site_id, 'service_ids': [v.service_id for v in services],
                     'base_weight': base, 'weight_now': weight_now, 'tier': tier, 'reasons': reasons,
                     'evidence_ids': sorted(set(evidence)), 'waited_min': max(0, now - _down_since(state, site.site_id)),
                     'severe_at_min': severe_at, 'scheduled_at_min': scheduled, 'at_risk': at_risk})
    current = _ranks(rows, 'scheduled_at_min')
    previous = None
    if previous_plan is not None:
        prior = [{**r, 'scheduled_at_min': _scheduled(previous_plan, state, r['site_id'])} for r in rows]
        previous = _ranks(prior, 'scheduled_at_min')
    for r in rows:
        r['rank'] = current[r['site_id']]
        r['previous_rank'] = previous[r['site_id']] if previous else None
    return sorted(rows, key=lambda r: r['rank'])
