export type CityViewPreference = 'modern' | 'classic';

const storageKey = (email: string) => `ironwinter-city-view:${email}`;

export function readCityViewPreference(email: string): CityViewPreference {
  try {
    const value = localStorage.getItem(storageKey(email));
    if (value === 'classic' || value === 'modern') return value;
  } catch { /* private mode or blocked storage */ }
  return 'modern';
}

export function writeCityViewPreference(email: string, view: CityViewPreference) {
  try {
    localStorage.setItem(storageKey(email), view);
  } catch { /* ignore */ }
}