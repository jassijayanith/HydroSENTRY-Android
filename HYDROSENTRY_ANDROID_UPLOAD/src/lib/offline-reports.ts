import * as SQLite from 'expo-sqlite';
import * as FileSystem from 'expo-file-system/legacy';

export type SyncStatus = 'PENDING' | 'SYNCING' | 'SYNCED' | 'FAILED';

export type FloodReportPayload = {
  client_id: string;
  reporter_type: 'Guest' | 'Registered';
  reporter_name: string | null;
  phone: string | null;
  district: string;
  location_name: string;
  latitude: number | null;
  longitude: number | null;
  location_method: 'gps' | 'map' | 'manual';
  severity: 'Low' | 'Moderate' | 'Severe';
  description: string;
};

export type QueuedReport = {
  client_id: string;
  payload: FloodReportPayload;
  photo_uri: string | null;
  sync_status: SyncStatus;
  server_reference: string | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
};

let database: SQLite.SQLiteDatabase | null = null;

export function createClientId(): string {
  // Stable ID is generated once when the report is saved and reused on retries.
  return `FL-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

export async function getOfflineDatabase(): Promise<SQLite.SQLiteDatabase> {
  if (database) return database;

  database = await SQLite.openDatabaseAsync('floodlens-offline.db');

  await database.execAsync(`
    PRAGMA journal_mode = WAL;

    CREATE TABLE IF NOT EXISTS offline_reports (
      client_id TEXT PRIMARY KEY NOT NULL,
      payload_json TEXT NOT NULL,
      photo_uri TEXT,
      sync_status TEXT NOT NULL DEFAULT 'PENDING',
      server_reference TEXT,
      last_error TEXT,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
    );

    CREATE INDEX IF NOT EXISTS idx_offline_reports_status
    ON offline_reports(sync_status, created_at);
  `);

  // If the app was closed while uploading, safely retry on next launch.
  await database.runAsync(
    `UPDATE offline_reports
     SET sync_status = 'PENDING',
         updated_at = ?
     WHERE sync_status = 'SYNCING'`,
    new Date().toISOString()
  );

  return database;
}

export async function persistPhoto(
  sourceUri: string,
  clientId: string,
  mimeType?: string | null,
  originalFileName?: string | null
): Promise<string> {
  const directory = FileSystem.documentDirectory;
  if (!directory) {
    throw new Error('App document storage is unavailable.');
  }

  const extensionFromName = originalFileName?.match(/\.(jpg|jpeg|png|webp)$/i)?.[0];
  const extensionFromMime =
    mimeType === 'image/png' ? '.png' :
    mimeType === 'image/webp' ? '.webp' : '.jpg';
  const extension = extensionFromName || extensionFromMime;
  const destination = `${directory}floodlens-${clientId}${extension}`;

  await FileSystem.copyAsync({
    from: sourceUri,
    to: destination,
  });

  return destination;
}

export async function enqueueReport(
  payload: FloodReportPayload,
  photoUri: string | null
): Promise<void> {
  const db = await getOfflineDatabase();
  const now = new Date().toISOString();

  await db.runAsync(
    `INSERT INTO offline_reports
      (client_id, payload_json, photo_uri, sync_status,
       server_reference, last_error, created_at, updated_at)
     VALUES (?, ?, ?, 'PENDING', NULL, NULL, ?, ?)`,
    payload.client_id,
    JSON.stringify(payload),
    photoUri,
    now,
    now
  );
}

export async function getQueuedReports(): Promise<QueuedReport[]> {
  const db = await getOfflineDatabase();
  const rows = await db.getAllAsync<{
    client_id: string;
    payload_json: string;
    photo_uri: string | null;
    sync_status: SyncStatus;
    server_reference: string | null;
    last_error: string | null;
    created_at: string;
    updated_at: string;
  }>(
    `SELECT client_id, payload_json, photo_uri, sync_status,
            server_reference, last_error, created_at, updated_at
     FROM offline_reports
     ORDER BY created_at DESC`
  );

  return rows.map(row => ({
    client_id: row.client_id,
    payload: JSON.parse(row.payload_json) as FloodReportPayload,
    photo_uri: row.photo_uri,
    sync_status: row.sync_status,
    server_reference: row.server_reference,
    last_error: row.last_error,
    created_at: row.created_at,
    updated_at: row.updated_at,
  }));
}

export async function getPendingReports(): Promise<QueuedReport[]> {
  const db = await getOfflineDatabase();
  const rows = await db.getAllAsync<{
    client_id: string;
    payload_json: string;
    photo_uri: string | null;
    sync_status: SyncStatus;
    server_reference: string | null;
    last_error: string | null;
    created_at: string;
    updated_at: string;
  }>(
    `SELECT client_id, payload_json, photo_uri, sync_status,
            server_reference, last_error, created_at, updated_at
     FROM offline_reports
     WHERE sync_status IN ('PENDING', 'FAILED')
     ORDER BY created_at ASC`
  );

  return rows.map(row => ({
    client_id: row.client_id,
    payload: JSON.parse(row.payload_json) as FloodReportPayload,
    photo_uri: row.photo_uri,
    sync_status: row.sync_status,
    server_reference: row.server_reference,
    last_error: row.last_error,
    created_at: row.created_at,
    updated_at: row.updated_at,
  }));
}

export async function markReportSyncing(clientId: string): Promise<void> {
  const db = await getOfflineDatabase();
  await db.runAsync(
    `UPDATE offline_reports
     SET sync_status = 'SYNCING', last_error = NULL, updated_at = ?
     WHERE client_id = ?`,
    new Date().toISOString(),
    clientId
  );
}

export async function markReportSynced(
  clientId: string,
  serverReference: string
): Promise<void> {
  const db = await getOfflineDatabase();
  await db.runAsync(
    `UPDATE offline_reports
     SET sync_status = 'SYNCED', server_reference = ?,
         last_error = NULL, updated_at = ?
     WHERE client_id = ?`,
    serverReference,
    new Date().toISOString(),
    clientId
  );
}

export async function markReportFailed(
  clientId: string,
  errorMessage: string
): Promise<void> {
  const db = await getOfflineDatabase();
  await db.runAsync(
    `UPDATE offline_reports
     SET sync_status = 'FAILED', last_error = ?, updated_at = ?
     WHERE client_id = ?`,
    errorMessage.slice(0, 500),
    new Date().toISOString(),
    clientId
  );
}
