import {expect, test} from 'vitest';
import {plotPanelDescriptionKey, plotPanelTitleKey, trialCostIconsEnabled} from './plotPanelLabels';

test('trial locked plot uses locked heading and drops empty-plot description', () => {
  const plot = {unlocked: false, building: null};
  expect(plotPanelTitleKey(plot, 'trial')).toBe('lockedPlotHeading');
  expect(plotPanelDescriptionKey(plot, 'trial')).toBeNull();
});

test('classic locked plot keeps empty-plot copy', () => {
  const plot = {unlocked: false, building: null};
  expect(plotPanelTitleKey(plot, 'classic')).toBe('emptyPlot');
  expect(plotPanelDescriptionKey(plot, 'classic')).toBe('emptyPlotDescription');
});

test('trial cost icons only in trial surface', () => {
  expect(trialCostIconsEnabled('trial')).toBe(true);
  expect(trialCostIconsEnabled('classic')).toBe(false);
});