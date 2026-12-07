"""Build DEMO-006, the Gap 2 incident: a waiting site whose battery runs out early.

Writes the raw source, the visible input and the evaluator truth (the same
layout prepare_data.py produces), then refreshes their rows in
data/file_manifest.csv. DEMO-006 is not in the case index, so prepare_data.py
neither rebuilds nor removes it. Tune the numbers in TUNING and re-run:

    python scripts/build_demo006.py

Area C (S03) has no mains power and, per the operator's NMS at minute 0, is on
battery until minute 600. In truth the battery ends at minute 90; the NMS
reports this at minute 60 (a simulated feed, not a real operator API).
"""
from __future__ import annotations

import csv
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.prepare_data import csv_rows, write_json  # noqa: E402

RAW = ROOT / 'data/raw/synthetic/demo/DEMO-006.json'
INPUT = ROOT / 'data/processed/agent_inputs/demo/DEMO-006.json'
TRUTH = ROOT / 'data/evaluation/ground_truth/demo/DEMO-006.json'
MANIFEST = ROOT / 'data/file_manifest.csv'

TUNING = {
    'travel': {'S01': 25, 'S02': 15, 'S03': 10, 'S04': 10},   # depot <-> site, minutes
    'eq_s01': 45, 'eq_s02': 120, 'bh_l04': 90,
    'visible_backup_until': 600,    # what the NMS says at minute 0
    'actual_backup_until': 90,      # when the battery really ends
    'event_at': 60,                 # when the NMS reports the degraded battery
    'generator_autonomy': 720,
}


def build(t=TUNING):
    policy = {
        'approved_for_simulation': True, 'critical_weight': 5, 'evidence_id': 'POLICY-001',
        'evidence_rule': 'Authoritative evidence must be consistent; equally authoritative conflicts require '
                         'confirmation. Recency alone does not verify a fact.',
        'max_generator_deployments_per_scenario': 1,
        'on_crew_loss': 'Pause affected unfinished work and request operator review; preserve completed repairs.',
        'standard_weight': 1,
        'escalation': {'wait_steps': [[120, 1], [240, 2]], 'escalate_within_min': 60,
                       'evidence_id': 'POLICY-001-ESC'},
    }
    sites = [{'coordinate_system': 'synthetic_local_grid', 'label': f'Fictional site 0{i}',
              'site_id': f'S0{i}', 'x': (i - 1) * 10, 'y': 0} for i in range(1, 5)]
    sites[2].update(backup_until_min=t['visible_backup_until'], backup_evidence_id='NMS-001')
    services = [
        {'critical': True, 'label': 'Fictional critical facility', 'site_id': 'S01', 'weight': 5},
        {'critical': False, 'label': 'Fictional service 02', 'site_id': 'S02', 'weight': 1},
        {'critical': False, 'label': 'Fictional service 03 (on battery)', 'site_id': 'S03', 'weight': 1},
        {'critical': False, 'label': 'Fictional service 04', 'site_id': 'S04', 'weight': 1},
    ]
    for i, s in enumerate(services, 1):
        s.update(service_id=f'V0{i}', policy_evidence_id='POLICY-001')
    crews = [
        {'available_from_min': 0, 'available_until_min': 720, 'crew_id': 'C1', 'location': 'DEPOT',
         'skills': ['equipment', 'generator']},
        {'available_from_min': 0, 'available_until_min': 720, 'crew_id': 'C2', 'location': 'DEPOT',
         'skills': ['backhaul']},
    ]
    generators = [{'autonomy_minutes': t['generator_autonomy'], 'available': True, 'deployment_minutes': 15,
                   'generator_id': 'G1', 'location': 'DEPOT', 'max_deployments': 1}]
    site_state = {'S01': (False, True), 'S02': (False, True), 'S03': (True, False), 'S04': (True, True)}
    links = {'L01': True, 'L02': True, 'L03': True, 'L04': False}
    roads = {f'R0{i}': True for i in range(1, 5)}
    reports = [
        ('REP-001', 'authoritative_snapshot', 'S01: equipment has failed.'),
        ('REP-002', 'authoritative_snapshot', 'S02: equipment has failed.'),
        ('REP-003', 'authoritative_snapshot', 'S03: grid power is unavailable.'),
        ('REP-004', 'authoritative_snapshot', 'L04: backhaul link has failed.'),
        ('NMS-001', 'authoritative_snapshot',
         f"NMS telemetry: S03 mains down, running on battery until minute {t['visible_backup_until']}."),
        ('SOC-001', 'unverified_message', 'Social media post: URGENT!!! S04 is down, fix it first or we complain.'),
    ]
    scenario = {
        'schema_version': '0.1', 'scenario_id': 'DEMO-006',
        'region_label': 'Fictional network in a Sri Lanka demonstration context',
        'current_time_min': 0, 'horizon_min': 720, 'core_id': 'CORE', 'depot_id': 'DEPOT',
        'sites': sites,
        'links': [{'child': f'S0{i}', 'link_id': f'L0{i}', 'parent': 'CORE'} for i in range(1, 5)],
        'roads': [{'from': 'DEPOT', 'road_id': f'R0{i}', 'to': f'S0{i}', 'travel_minutes': t['travel'][f'S0{i}']}
                  for i in range(1, 5)],
        'services': services, 'crews': crews, 'generators': generators,
        'observed_state': {
            'sites': {k: {'equipment_ok': eq, 'grid_power_ok': grid} for k, (eq, grid) in site_state.items()},
            'links': links, 'roads': roads},
        'action_options': [
            {'action_id': 'EQ-S01', 'duration_minutes': t['eq_s01'], 'kind': 'equipment_repair',
             'location': 'S01', 'required_skill': 'equipment', 'target_id': 'S01'},
            {'action_id': 'EQ-S02', 'duration_minutes': t['eq_s02'], 'kind': 'equipment_repair',
             'location': 'S02', 'required_skill': 'equipment', 'target_id': 'S02'},
            {'action_id': 'BH-L04', 'duration_minutes': t['bh_l04'], 'kind': 'link_repair',
             'location': 'S04', 'required_skill': 'backhaul', 'target_id': 'L04'},
            {'action_id': 'GEN-G1-S03', 'duration_minutes': 15, 'generator_id': 'G1', 'kind': 'generator_deploy',
             'location': 'S03', 'required_skill': 'generator', 'target_id': 'S03'},
        ],
        # Same order prepare_data.py gives processed reports.
        'reports': sorted([{'observed_at_min': 0, 'received_at_min': 0, 'report_id': rid, 'source_type': src,
                            'text': text} for rid, src, text in reports],
                          key=lambda r: (r['received_at_min'], r['observed_at_min'], r['report_id'])),
        'policy': policy,
    }
    truth_sites = {k: {'equipment_ok': eq, 'grid_power_ok': grid} for k, (eq, grid) in site_state.items()}
    truth_sites['S03']['backup_until_min'] = t['actual_backup_until']
    left = t['actual_backup_until'] - t['event_at']
    truth = {
        'scenario_id': 'DEMO-006',
        'sites': truth_sites, 'links': links, 'roads': roads, 'crews': crews, 'generators': generators,
        'future_events': [{
            'event_id': 'EV-NMS-S03-BATTERY', 'at_min': t['event_at'],
            'operator_report': {'report_id': 'NMS-002', 'source_type': 'authoritative_snapshot',
                                'observed_at_min': t['event_at'],
                                'text': f'NMS telemetry: S03 battery degraded, about {left} minutes left.'},
            'truth_patch': {'site_id': 'S03', 'backup_until_min': t['actual_backup_until']},
        }],
        'expected_report_facts': [
            {'attribute': attr, 'expected_resolution': 'verified', 'report_id': rid, 'reported_value': False,
             'target_id': target, 'target_type': typ}
            for rid, typ, target, attr in [('REP-001', 'site', 'S01', 'equipment_ok'),
                                           ('REP-002', 'site', 'S02', 'equipment_ok'),
                                           ('REP-003', 'site', 'S03', 'grid_power_ok'),
                                           ('REP-004', 'link', 'L04', 'backhaul_ok')]],
        'missing_facts': [],
        'distractor_reports': [{'expected_resolution': 'no_operational_fact', 'kind': 'social_media',
                                'report_id': 'SOC-001'}],
        'evaluation_notes': [
            'Gap 2 demonstration case, hand-built by scripts/build_demo006.py; not part of any benchmark.',
            'The NMS feed is simulated: the battery degradation arrives as a scheduled incident event.',
            'Hidden truth is for evaluation/simulation, never an agent tool.',
        ],
    }
    return scenario, truth


def refresh_manifest():
    """Same rows prepare_data.py would write for these two files."""
    with MANIFEST.open(encoding='utf-8', newline='') as stream:
        rows = list(csv.DictReader(stream))
    names = {p.relative_to(ROOT).as_posix() for p in (RAW, INPUT, TRUTH)}
    rows = [r for r in rows if r['path'] not in names]
    for path in (RAW, INPUT, TRUTH):
        content = path.read_bytes()
        rows.append({'path': path.relative_to(ROOT).as_posix(), 'bytes': len(content),
                     'sha256': hashlib.sha256(content).hexdigest(), 'origin': 'synthetic'})
    order = {'data/raw': 0, 'data/processed': 1, 'data/evaluation': 2}
    rows.sort(key=lambda r: (order['/'.join(r['path'].split('/')[:2])], r['path']))
    csv_rows(MANIFEST, rows, ['path', 'bytes', 'sha256', 'origin'])


if __name__ == '__main__':
    scenario, truth = build()
    metadata = {'category': 'gap2_battery_deterioration', 'intended_split': 'demo',
                'origin': 'hand-built by scripts/build_demo006.py for the Gap 2 finals demo',
                'review_status': 'UNREVIEWED_DRAFT', 'scenario_id': 'DEMO-006', 'seed': None,
                'site_count': len(scenario['sites']), 'split_status': 'demo only; not in the case index or any benchmark'}
    write_json(RAW, {'metadata': metadata, 'agent_input': scenario, 'evaluation_truth': truth})
    write_json(INPUT, scenario)
    write_json(TRUTH, truth)
    refresh_manifest()
    print('Wrote', ', '.join(str(p.relative_to(ROOT)) for p in (RAW, INPUT, TRUTH)), '; manifest refreshed.')
