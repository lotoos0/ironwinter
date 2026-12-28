import {expect, test} from 'vitest';
import {trialCostIconsEnabled} from './plotPanelLabels';

test('trial cost rows request icon slot in trial surface only', () => {
  expect(trialCostIconsEnabled('trial')).toBe(true);
  const classic = trialCostIconsEnabled('classic');
  expect(classic).toBe(false);
});