"""Build the finite M5 faction progression report from pytest -s output."""
import argparse
import json
from pathlib import Path
import re


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('log', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    cases = [json.loads(match) for match in re.findall(r'M5_MYTHIC_CASE (\{[^\n]+\})', args.log.read_text(encoding='utf-8-sig'))]
    expected = {'black_oil', 'iron_rail', 'eternal_flame', 'foundry'}
    if len(cases) != 4 or {c['faction'] for c in cases} != expected:
        raise ValueError('Expected exactly one measured result for each faction')
    if any(c['speed'] != 10 or c['seed'] != 46 or c['minimum_population'] < 100
           or set(c['returned_kinds']) != {'raider_camp', 'abandoned_depot', 'automaton_site'} for c in cases):
        raise ValueError('Input does not meet the recorded scenario gates')
    document = {
        'scope': 'Finite normal economy to equipped Mythic progression, not full faction parity or M5 acceptance',
        'catalog': 'special-commanders-1',
        'catalog_hash': '4912f8592eadd60003c8b0d0a0d1162c749993df6b738975ec684da76a85c317',
        'command': 'docker compose run --rm test sh -c ".venv/bin/pytest tests/test_m5_mythic_progression.py -q -s -x"',
        'measurement_date': '2026-11-30',
        'clock_fixture': 'The isolated test harness holds initial wall-time drift paused at epoch0; elapsed simulation uses authenticated audited GM advances, not player clock controls. The independent GUI journey uses a normal running clock.',
        'method': 'Real HTTP construction, priorities, resource waits, nine research completions, training, three scout/expedition/return pairs, paid Mythic hire, earned rifle equip, assignment and frozen quote; audited GM clock advances only',
        'assertions': ['Zero development resource grants', 'Real authored costs and shared technology prerequisites',
            'Distinct camp victory progress only on physical return', 'Exact recorded battle replays after later commander acquisition',
            'Level1 without gifted XP or equipment on recruitment', 'Earned hardened rifle and actual army effects after equipping'],
        'limitations': ['One seed and one schedule per faction at x10', 'Not an optimal build order',
            'Does not certify x1/x5 full Mythic progression, all climates, raid defense, full research tree, comeback or release load'],
        'cases': sorted(cases, key=lambda c: c['faction']),
    }
    args.output.write_text(json.dumps(document, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print(f'Recorded {len(cases)} actual faction cases in {args.output}')


if __name__ == '__main__':
    main()
