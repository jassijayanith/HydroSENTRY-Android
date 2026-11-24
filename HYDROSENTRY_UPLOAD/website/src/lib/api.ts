const configuredApiUrl = (
  import.meta as ImportMeta & { env?: { VITE_API_URL?: string } }
).env?.VITE_API_URL;

export const API_BASE_URL = (
  configuredApiUrl?.trim() ||
  `${window.location.protocol}//${window.location.hostname}:8000`
).replace(/\/$/, '');
