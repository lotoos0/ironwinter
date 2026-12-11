import { describe, expect, it } from 'vitest';
import { coalitionName } from './coalitionNames';

describe('frozen coalition army labels', () => {
  it('translates only actual system garrisons, including round/table labels', () => {
    for (const label of ['City garrison', 'Garnizon miasta']) {
      expect(coalitionName({ formation_names: { a: 'Garrison' }, formation_kinds: { a: 'garrison' } },
        'a', key => key === 'militaryUI.garrison' ? label : key)).toBe(label);
    }
  });
  it('preserves a player field army named Garrison', () => {
    expect(coalitionName({ formation_names: { a: 'Garrison' }, formation_kinds: { a: 'field' } },
      'a', key => key)).toBe('Garrison');
  });
  it('keeps older payload names and the existing unknown opponent fallback', () => {
    expect(coalitionName({ formation_names: { a: 'Custom name' } }, 'a', key => key)).toBe('Custom name');
    expect(coalitionName({ formation_names: {} }, 'unknown', key => key)).toBe('expeditionUI.opponent');
  });
});
