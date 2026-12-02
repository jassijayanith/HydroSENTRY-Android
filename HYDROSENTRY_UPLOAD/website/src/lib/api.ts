const configuredApiUrl = (
  import.meta as ImportMeta & { env?: { VITE_API_URL?: string } }
).env?.VITE_API_URL;

const isNativeApp =
  typeof window !== 'undefined' &&
  window.location.protocol === 'capacitor:';

export const API_BASE_URL = (
  configuredApiUrl?.trim() ||
  (isNativeApp
    ? 'http://192.168.55.92:8000'
    : `${window.location.protocol}//${window.location.hostname}:8000`)
).replace(/\/$/, '');
