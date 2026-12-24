export type CityViewPreference = 'modern' | 'classic';

const storageKey = (email: string) => `ironwinter-city-view:${email}`;
const sessionPrefs = new Map<string, CityViewPreference>();

export function readCityViewPreference(email: string): CityViewPreference {
  const cached = sessionPrefs.get(email);
  if (cached) return cached;
  try {
    const value = localStorage.getItem(storageKey(email));
    if (value === 'classic' || value === 'modern') {
      sessionPrefs.set(email, value);
      return value;
    }
  } catch { /* private mode or blocked storage */ }
  return 'modern';
}

export function writeCityViewPreference(email: string, view: CityViewPreference) {
  sessionPrefs.set(email, view);
  try {
    localStorage.setItem(storageKey(email), view);
  } catch { /* ignore */ }
}