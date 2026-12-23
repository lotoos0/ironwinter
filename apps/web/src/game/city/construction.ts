import type {City} from '../../api/client';
import type {components} from '../../api/schema';
import {duration} from '../common';

export type CityJob = components['schemas']['JobView'];

export function activeConstructionJobs(city: City): CityJob[] {
  return city.jobs.filter(job => job.status === 'active');
}

export function plotConstructionJob(city: City, plotNumber: number): CityJob | undefined {
  return activeConstructionJobs(city).find(job => job.plot === plotNumber);
}

export function resolvePlotQuote(city: City, plotNumber: number, choice: string) {
  const plot = city.plots.find(p => p.number === plotNumber)!;
  return plot.quotes.find(q => q.building === choice)
    || plot.quotes.find(q => q.research_unlocked !== false)
    || plot.quotes[0];
}

export function constructionBlocked(commandBusy: boolean, stale: boolean, catchingUp: boolean) {
  return commandBusy || stale || catchingUp;
}

/** Matches the classic queue timer: client-projected due time, frozen while paused. */
export function jobTimerLabel(job: CityJob, gameUs: number): string {
  if (job.paused_reason) return '';
  return duration(Math.max(0, job.due_us - gameUs));
}