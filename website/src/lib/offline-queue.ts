import { API_BASE_URL } from './api';

export type QueueStatus = 'PENDING' | 'SYNCING' | 'SYNCED' | 'FAILED';

export interface WebReportPayload {
  reporter_type: 'Guest' | 'Registered';
  reporter_name: string | null;
  phone: string | null;
  district: string;
  location_name: string | null;
  latitude: number | null;
  longitude: number | null;
  location_method: 'gps' | 'map' | 'manual';
  severity: 'Low' | 'Moderate' | 'Severe';
  description: string;
  client_id: string;
}

export interface QueuedWebReport {
  client_id: string;
  payload: WebReportPayload;
  photo: Blob | null;
  photo_name: string | null;
  status: QueueStatus;
  server_reference: string | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

const DB_NAME = 'floodlens-web-offline';
const DB_VERSION = 1;
const STORE_NAME = 'reports';

let databasePromise: Promise<IDBDatabase> | null = null;
let syncInProgress = false;

function openDatabase(): Promise<IDBDatabase> {
  if (typeof indexedDB === 'undefined') {
    return Promise.reject(new Error('This browser does not support local offline storage.'));
  }

  if (!databasePromise) {
    const opening: Promise<IDBDatabase> = new Promise<IDBDatabase>((resolve, reject) => {
      const request = indexedDB.open(DB_NAME, DB_VERSION);
      request.onupgradeneeded = () => {
        const db = request.result;
        if (!db.objectStoreNames.contains(STORE_NAME)) {
          const store = db.createObjectStore(STORE_NAME, { keyPath: 'client_id' });
          store.createIndex('status', 'status', { unique: false });
          store.createIndex('created_at', 'created_at', { unique: false });
        }
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error || new Error('Could not open offline storage.'));
      request.onblocked = () => reject(new Error('Offline storage is blocked by another browser tab.'));
    });

    databasePromise = opening.catch((error) => {
      databasePromise = null;
      throw error;
    });
  }

  return databasePromise!;
}

function transactionDone(transaction: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    transaction.oncomplete = () => resolve();
    transaction.onerror = () => reject(transaction.error || new Error('Offline storage transaction failed.'));
    transaction.onabort = () => reject(transaction.error || new Error('Offline storage transaction was cancelled.'));
  });
}

export async function saveQueuedReport(
  payload: WebReportPayload,
  photo: File | null
): Promise<void> {
  const db = await openDatabase();
  const now = new Date().toISOString();
  const record: QueuedWebReport = {
    client_id: payload.client_id,
    payload,
    photo: photo ? photo.slice(0, photo.size, photo.type) : null,
    photo_name: photo?.name ?? null,
    status: 'PENDING',
    server_reference: null,
    last_error: null,
    created_at: now,
    updated_at: now,
  };

  const transaction = db.transaction(STORE_NAME, 'readwrite');
  transaction.objectStore(STORE_NAME).put(record);
  await transactionDone(transaction);
}

export async function getQueuedWebReports(): Promise<QueuedWebReport[]> {
  const db = await openDatabase();
  const transaction = db.transaction(STORE_NAME, 'readonly');
  const request = transaction.objectStore(STORE_NAME).getAll();
  const records = await new Promise<QueuedWebReport[]>((resolve, reject) => {
    request.onsuccess = () => resolve(request.result as QueuedWebReport[]);
    request.onerror = () => reject(request.error || new Error('Could not read offline reports.'));
  });
  await transactionDone(transaction);
  return records.sort((a, b) => b.created_at.localeCompare(a.created_at));
}

async function updateRecord(
  clientId: string,
  update: Partial<QueuedWebReport>
): Promise<void> {
  const db = await openDatabase();
  const transaction = db.transaction(STORE_NAME, 'readwrite');
  const store = transaction.objectStore(STORE_NAME);
  const request = store.get(clientId);

  await new Promise<void>((resolve, reject) => {
    request.onsuccess = () => {
      const current = request.result as QueuedWebReport | undefined;
      if (!current) {
        resolve();
        return;
      }
      store.put({
        ...current,
        ...update,
        updated_at: new Date().toISOString(),
      } satisfies QueuedWebReport);
      resolve();
    };
    request.onerror = () => reject(request.error || new Error('Could not update offline report.'));
  });
  await transactionDone(transaction);
}

function responseError(detail: unknown): string {
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map((item) => {
      if (item && typeof item === 'object' && 'msg' in item) {
        return String((item as { msg: unknown }).msg);
      }
      return 'Invalid report field';
    }).join(' ');
  }
  return 'The server rejected this report.';
}

async function uploadQueuedReport(record: QueuedWebReport): Promise<void> {
  let response: Response;

  if (record.photo) {
    const body = new FormData();
    body.append('report_data', JSON.stringify(record.payload));
    body.append('photo', record.photo, record.photo_name || 'flood-photo');
    response = await fetch(`${API_BASE_URL}/api/reports/with-photo`, {
      method: 'POST',
      body,
    });
  } else {
    response = await fetch(`${API_BASE_URL}/api/reports`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(record.payload),
    });
  }

  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = result && typeof result === 'object' ? (result as { detail?: unknown }).detail : undefined;
    throw new Error(responseError(detail));
  }

  const reference = result && typeof result === 'object'
    ? (result as { reference?: string }).reference
    : undefined;
  if (!reference) {
    throw new Error('The server response did not include a report reference.');
  }

  await updateRecord(record.client_id, {
    status: 'SYNCED',
    server_reference: reference,
    last_error: null,
  });
}

export async function syncPendingWebReports(): Promise<void> {
  if (syncInProgress || !navigator.onLine) return;
  syncInProgress = true;

  try {
    const records = await getQueuedWebReports();
    const pending = records.filter((record) => record.status === 'PENDING' || record.status === 'FAILED');

    for (const record of pending) {
      if (!navigator.onLine) break;
      await updateRecord(record.client_id, { status: 'SYNCING', last_error: null });
      try {
        await uploadQueuedReport(record);
      } catch (error) {
        const message = error instanceof Error ? error.message : 'Unknown upload error.';
        await updateRecord(record.client_id, { status: 'FAILED', last_error: message });
        // Continue with the next item; one invalid record should not block the queue.
      }
    }
  } finally {
    syncInProgress = false;
  }
}

export async function retryWebReport(clientId: string): Promise<void> {
  if (!navigator.onLine) {
    throw new Error('You are offline. Reconnect to the internet before retrying.');
  }
  if (syncInProgress) {
    throw new Error('A synchronisation is already running. Please wait a moment.');
  }

  syncInProgress = true;
  try {
    const records = await getQueuedWebReports();
    const record = records.find((item) => item.client_id === clientId);
    if (!record || record.status === 'SYNCED') return;

    await updateRecord(clientId, { status: 'SYNCING', last_error: null });
    try {
      await uploadQueuedReport({ ...record, status: 'SYNCING' });
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Unknown upload error.';
      await updateRecord(clientId, { status: 'FAILED', last_error: message });
      throw error;
    }
  } finally {
    syncInProgress = false;
  }
}
