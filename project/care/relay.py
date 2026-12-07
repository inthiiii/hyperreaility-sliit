"""Community Relay (Gap 1): ways to reach a waiting community that has no network.

Deterministic templates over the visible incident and the current plan only.
No model calls, no hidden truth, no external services, and nothing here changes
the schedule. Every sentence is built from recorded facts: a planned time is
called a plan, authorities are generic categories, and nothing promises aid.
"""
from __future__ import annotations

from math import hypot

from project.core.priority_monitor import backup_powered

AUTHORITY = {'food': 'Relief distribution team', 'water': 'Water relief team', 'medicine': 'Medical response team',
             'shelter': 'Local disaster management team', 'evacuation': 'Emergency rescue authority',
             'power_charging': 'Local disaster management team', 'communication': 'Telecom support coordinator'}

NEED_LABELS = {'food': 'food', 'water': 'water', 'medicine': 'medicine', 'shelter': 'shelter',
               'evacuation': 'evacuation', 'power_charging': 'power or phone charging',
               'communication': 'communication'}

GUIDANCE = ('Stay together at the meeting point so help can find you. '
            'Keep phones on low-power mode and share one charged phone for calls. '
            'Pass this message on to neighbours who cannot read it.')

URGENT = ('If anyone is in immediate danger, seek emergency help now through any safe channel '
          '(a working phone, a neighbour, a passing vehicle). Do not wait for the network to be repaired.')


def recommend_authorities(needs) -> list[str]:
    """Generic authority categories for the recorded needs, in first-seen order. Never contacts."""
    out = []
    for need in needs:
        name = AUTHORITY.get(need)
        if name and name not in out:
            out.append(name)
    return out


def _site_up(state, site_id, minute, parents, sites):
    """Visible verified state only: the site and every site above it to the core work at `minute`."""
    s = state.scenario
    obs = state.resolved_observations
    cursor, until = site_id, None
    while cursor != s.core_id:
        parent, link_id = parents[cursor]
        site = sites[cursor]
        generator = [a.expires_at_min for a in s.active_generators
                     if a.site_id == cursor and a.expires_at_min > minute]
        grid = obs.sites[cursor].grid_power_ok is True
        battery = backup_powered(site, minute)
        if obs.sites[cursor].equipment_ok is not True or obs.links[link_id] is not True:
            return False, None
        if not (grid or battery or generator):
            return False, None
        if not grid:
            # Power that runs out: the later of battery and generator.
            end = max([*generator, *([site.backup_until_min] if battery else [])])
            until = end if until is None else min(until, end)
        cursor = parent
    return True, until


def signal_points(state, plan, site_id, minute) -> list[dict]:
    """Working sites nearest to `site_id` at `minute`, from verified evidence only.

    `plan` is accepted for the shared contract but not used: a planned repair is
    not a working signal yet. Distance is straight-line on the synthetic map grid.
    `until_min` is when the site's (or an upstream site's) battery or generator runs out.
    """
    s = state.scenario
    sites = {x.site_id: x for x in s.sites}
    parents = {l.child: (l.parent, l.link_id) for l in s.links}
    here = sites[site_id]
    out = []
    for other in s.sites:
        up, until = _site_up(state, other.site_id, minute, parents, sites)
        if not up:
            continue
        out.append({'site_id': other.site_id, 'label': other.label,
                    'distance': round(hypot(other.x - here.x, other.y - here.y), 1),
                    'until_min': until, 'local': other.site_id == site_id})
    return sorted(out, key=lambda r: (r['distance'], r['site_id']))


def crew_contacts(plan, site_id, scenario=None) -> list[dict]:
    """First planned time each crew reaches `site_id`, from the plan's routes.

    A crew working at the site arrives at its work start. A crew only passing
    through gets a time when `scenario` (for road travel minutes) is given.
    These are planned times, not dispatch.
    """
    if plan is None:
        return []
    travel = {}
    if scenario is not None:
        for road in scenario.roads:
            travel[frozenset((road.origin, road.to))] = road.travel_minutes
    first = {}
    for action in plan.actions:
        route = action.travel_route
        if site_id not in route:
            continue
        if route[-1] == site_id:
            arrives, passing = action.work_start_min, False
        elif scenario is not None:
            arrives, passing = action.departure_min, True
            for a, b in zip(route, route[1:]):
                arrives += travel[frozenset((a, b))]
                if b == site_id:
                    break
        else:
            continue
        best = first.get(action.crew_id)
        if best is None or arrives < best['arrives_min']:
            first[action.crew_id] = {'crew_id': action.crew_id, 'arrives_min': arrives,
                                     'action_id': action.action_id, 'passing': passing}
    return sorted(first.values(), key=lambda r: (r['arrives_min'], r['crew_id']))


def _needs(request):
    return ', '.join(NEED_LABELS.get(n, n) for n in request.needs)


def _people(request):
    text = f'{request.people_count} {"person" if request.people_count == 1 else "people"}'
    if request.vulnerable_count:
        text += f' ({request.vulnerable_count} vulnerable)'
    return text


def _clock(moment):
    return moment.strftime('%H:%M UTC, %d %b')


def _network(area_row):
    planned = area_row.get('scheduled_at_min') if area_row else None
    if planned is None:
        return 'No network repair is scheduled for this area yet.'
    return (f'Network repair for this area is planned to finish at incident minute {planned}. '
            'This is a plan, not a promise, and it may change.')


def referral_text(request, area_row) -> str:
    """A copyable referral for a generic authority category. Simulated: nothing is sent from here."""
    label = (area_row or {}).get('label') or request.site_id
    rank = (area_row or {}).get('network_rank')
    lines = [
        'RE:L!NK CARE referral (simulated; no message has been sent)',
        f'Incident: {request.scenario_id}',
        f'Area: {request.site_id} ({label}), meeting point: {request.landmark}',
        f'Group {request.group_ref}: {_people(request)}. Group counts may overlap with other reports.',
        f'Needs: {_needs(request)}',
        f'Suggested authority: {"; ".join(recommend_authorities(request.needs))}',
    ]
    if request.urgent:
        lines.append('URGENT: reported as urgent. Please assess immediately; do not wait for network restoration.')
    lines += [
        f'Source: {request.source}; relay channel: {request.relay_channel.replace("_", " ")}',
        f'Recorded by {request.recorded_by} at {_clock(request.created_at)}',
        (f'Network queue position: {rank}. ' if rank is not None else '') + _network(area_row),
        f'Next check-in with the community: {_clock(request.next_checkin_at)}',
        f'Reference: {request.request_id}',
    ]
    if request.notes:
        lines.insert(6, f'Notes: {request.notes}')
    return '\n'.join(lines)


def _signal_sentence(signal):
    if not signal:
        return 'No working network signal is known near you right now.'
    nearest = signal[0]
    if nearest['local']:
        if nearest['until_min'] is not None:
            return (f'Your local site works on battery or a generator until incident minute {nearest["until_min"]}: '
                    'charge phones and make important calls now.')
        return 'Your local site is working: you can make calls from your area.'
    text = (f'The nearest working signal is at {nearest["label"]} ({nearest["site_id"]}), '
            f'{nearest["distance"]} units away on the map grid.')
    if nearest['until_min'] is not None:
        text += f' It runs on stored power until incident minute {nearest["until_min"]}.'
    return text


def _crew_sentence(crews, site_id):
    if not crews:
        return None
    crew = crews[0]
    verb = 'is planned to pass' if crew['passing'] else 'is planned to work at'
    return (f'Crew {crew["crew_id"]} {verb} {site_id} from incident minute {crew["arrives_min"]}. '
            'A printed copy of your needs list and this update can travel with the crew. '
            'This is a planned time, not a dispatch.')


def community_update_text(request, area_row, signal, crews, guidance='') -> str:
    """A plain message for a community representative to pass on, from recorded facts only."""
    label = (area_row or {}).get('label') or request.site_id
    parts = [
        f'RE:L!NK CARE update for {request.landmark}, area {request.site_id} ({label}).',
        _network(area_row),
        _signal_sentence(signal),
    ]
    crew = _crew_sentence(crews, request.site_id)
    if crew:
        parts.append(crew)
    parts.append(f'We have recorded: {_needs(request)} for {_people(request)}. '
                 f'The request has been prepared for: {"; ".join(recommend_authorities(request.needs))} '
                 '(simulated referral; no aid is promised by this message).')
    if request.urgent:
        parts.append(URGENT)
    parts.append(guidance.strip() or GUIDANCE)
    parts.append(f'Next check-in: {_clock(request.next_checkin_at)}.')
    return '\n\n'.join(parts)
