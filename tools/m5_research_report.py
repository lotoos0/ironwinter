"""Export measured full-tree cases; refuse missing/duplicate faction evidence."""
import argparse
import json
from pathlib import Path
import re


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('log', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    cases = [json.loads(value) for value in re.findall(
        r'M5_FULL_RESEARCH_CASE (\{[^\n]+\})', args.log.read_text(encoding='utf-8-sig'))]
    factions = {'black_oil', 'iron_rail', 'eternal_flame', 'foundry'}
    if len(cases) != 4 or {case['faction'] for case in cases} != factions:
        raise ValueError('Expected one completed measurement per faction')
    for case in cases:
        if (case['seed'] != 46 or case['speed'] != 10 or len(set(case['completed'])) != 37
                or case['offline_population'] < 95
                or any(value < 0 for value in case['balances_milli'].values())):
            raise ValueError('Input does not satisfy the measured progression gates')
    report = {
        'scope': 'Normal full eligible research tree and one offline day, finite M5 evidence',
        'catalog': 'civic-progression-1',
        'catalog_hash': '9918fb2752e4b0f5bbb761c330a4555cb20a6bfa7db2d3931da3c2494da4f9dc',
        'command': 'docker compose run --rm test sh -c ".venv/bin/pytest tests/test_m5_full_research.py -q -s -x"',
        'method': 'Actual paid construction and 37 prerequisite-ordered studies per faction; '
                  'ordinary production/taxes fund all costs. Foreign faction studies denied. '
                  'After completion, advance 240 simulation hours without player intervention '
                  '(24 real hours at x10). No resource/research/unit/XP grants.',
        'clock_fixture': 'Isolated paused epoch removes wall-time jitter; only audited GM advances '
                         'supply elapsed time. This is not a player clock control.',
        'limitations': ['One seed, x10 and one explicit build order',
                        'One-simulation-hour completion polling and six-hour funding waits; '
                        'elapsed time includes schedule overhead and is not an optimal completion time',
                        'No continuous population monitoring',
                        'Not full faction parity, every climate, PvP comeback or release acceptance'],
        'cases': sorted(cases, key=lambda case: case['faction']),
    }
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print(f'Recorded {len(cases)} measured research cases in {args.output}')


if __name__ == '__main__':
    main()
