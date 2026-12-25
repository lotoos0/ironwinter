import type {TFunction} from 'i18next';
import type {City} from '../../api/client';
import {jobTimerLabel} from './construction';
import type {PlotBoardState} from './plotBoardState';

export function buildPlotAccessibleName(
  t: TFunction, state: PlotBoardState, gameUs: number, city: City,
  buildingTitle: string,
) {
  const parts = [
    t('plotLabel', {number: state.number + 1, building: buildingTitle}),
    t('ring', {number: state.ring}),
  ];
  if (!state.unlocked) {
    parts.push(t('lockedPlot'));
    return parts.join(' · ');
  }
  if (!state.building) parts.push(t('emptyPlot'));
  if (state.building && (state.level > 0 || state.job)) {
    parts.push(t('level', {number: state.level}));
  }
  if (state.job?.paused_reason) {
    parts.push(t('survivalUI.paused'), t(`pauseReasons.${state.job.paused_reason}`));
  } else if (state.job) {
    parts.push(t('buildingInProgress'), t('cityTrial.timeRemaining', {duration: jobTimerLabel(state.job, gameUs)}));
  } else if (state.mapLabel === 'damaged') {
    parts.push(t('cityTrial.damage'));
  }
  if (city.survival && state.temperatureCenti != null && state.building && state.level > 0) {
    parts.push(t('cityTrial.plotTemperature', {value: (state.temperatureCenti / 100).toFixed(1)}));
  }
  return parts.join(' · ');
}