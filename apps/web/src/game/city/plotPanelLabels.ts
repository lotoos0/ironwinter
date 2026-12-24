export type PanelSurface = 'classic' | 'trial';

export function plotPanelTitleKey(
  plot: {unlocked: boolean; building?: string | null},
  surface: PanelSurface,
): string {
  if (!plot.unlocked && surface === 'trial') return 'lockedPlotHeading';
  if (plot.building) return `buildings.${plot.building}`;
  return 'emptyPlot';
}

export function plotPanelDescriptionKey(
  plot: {unlocked: boolean; building?: string | null},
  surface: PanelSurface,
): string | null {
  if (!plot.unlocked && surface === 'trial') return null;
  if (plot.building) return `buildingDescriptions.${plot.building}`;
  return 'emptyPlotDescription';
}

export function trialCostIconsEnabled(surface: PanelSurface): boolean {
  return surface === 'trial';
}