import type {City} from '../../api/client';
import {plotConstructionJob} from './construction';

export type PlotBoardState = {
  number: number;
  ring: number;
  building: string | null;
  unlocked: boolean;
  level: number;
  condition: number | null;
  temperatureCenti: number | null;
  job: ReturnType<typeof plotConstructionJob>;
  showFinishedArt: boolean;
  mapLabel: 'locked' | 'constructing' | 'paused' | 'damaged' | 'level' | 'empty';
};

export function mergePlotBoard(city: City, ring: number, number: number): PlotBoardState {
  const plot = city.plots.find(p => p.number === number);
  const job = plot ? plotConstructionJob(city, number) : undefined;
  const building = plot?.building ?? null;
  const level = plot?.level ?? 0;
  const unlocked = plot?.unlocked ?? false;
  const condition = plot?.condition ?? null;
  const showFinishedArt = Boolean(building && level > 0);
  let mapLabel: PlotBoardState['mapLabel'] = 'empty';
  if (!unlocked) mapLabel = 'locked';
  else if (job?.paused_reason) mapLabel = 'paused';
  else if (job) mapLabel = 'constructing';
  else if (building && condition != null && condition < 1000) mapLabel = 'damaged';
  else if (building) mapLabel = 'level';
  return {number, ring, building, unlocked, level, condition, temperatureCenti: plot?.temperature_centi ?? null,
    job, showFinishedArt, mapLabel};
}