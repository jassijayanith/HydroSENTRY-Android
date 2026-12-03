import NetInfo from '@react-native-community/netinfo';
import * as FileSystem from 'expo-file-system/legacy';
import {
  getPendingReports,
  markReportFailed,
  markReportSynced,
  markReportSyncing,
  type QueuedReport,
} from './offline-reports';

export const FLOODLENS_API_URL = (process.env.EXPO_PUBLIC_API_URL || '').trim().replace(/\/+$/, '');

let syncInProgress = false;

function imageMimeType(uri: string): string {
  const cleanUri = uri.split('?')[0].toLowerCase();
  if (cleanUri.endsWith('.png')) return 'image/png';
  if (cleanUri.endsWith('.webp')) return 'image/webp';
  return 'image/jpeg';
}

async function uploadOneReport(item: QueuedReport): Promise<void> {
  if (!FLOODLENS_API_URL) {
    throw new Error('Backend URL is not configured. Set EXPO_PUBLIC_API_URL when building the app.');
  }
  await markReportSyncing(item.client_id);

  try {
    let status: number;
    let responseBody: string;

    if (item.photo_uri) {
      const fileInfo = await FileSystem.getInfoAsync(item.photo_uri);
      if (!fileInfo.exists) {
        throw new Error(`Saved photograph is missing: ${item.photo_uri}`);
      }

      console.log(`[FloodLens sync] Native multipart upload: ${item.client_id}`);

      // Expo SDK 58's fetch does not accept the legacy { uri, name, type }
      // FormData file descriptor. Use the native legacy upload API instead.
      const upload = await FileSystem.uploadAsync(
        `${FLOODLENS_API_URL}/api/reports/with-photo`,
        item.photo_uri,
        {
          httpMethod: 'POST',
          uploadType: FileSystem.FileSystemUploadType.MULTIPART,
          fieldName: 'photo',
          mimeType: imageMimeType(item.photo_uri),
          parameters: {
            report_data: JSON.stringify(item.payload),
          },
          headers: {
            Accept: 'application/json',
          },
        }
      );

      status = upload.status;
      responseBody = upload.body;
    } else {
      console.log(`[FloodLens sync] JSON upload: ${item.client_id}`);

      const response = await fetch(`${FLOODLENS_API_URL}/api/reports`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
        },
        body: JSON.stringify(item.payload),
      });

      status = response.status;
      responseBody = await response.text();
    }

    let result: any;
    try {
      result = JSON.parse(responseBody);
    } catch {
      throw new Error(
        `Server returned non-JSON response (HTTP ${status}): ${responseBody.slice(0, 250)}`
      );
    }

    if (status < 200 || status >= 300) {
      const detail =
        typeof result?.detail === 'string'
          ? result.detail
          : `Server returned HTTP ${status}`;
      throw new Error(detail);
    }

    if (!result?.reference) {
      throw new Error('Server response did not contain a report reference.');
    }

    await markReportSynced(item.client_id, result.reference);
    console.log(
      `[FloodLens sync] SYNCED ${item.client_id} -> ${result.reference}`
    );
  } catch (error) {
    const message =
      error instanceof Error ? error.message : String(error);

    await markReportFailed(item.client_id, message);
    console.error(`[FloodLens sync] FAILED ${item.client_id}: ${message}`);
  }
}

export async function syncPendingReports(): Promise<void> {
  // Lock before the first await. This prevents simultaneous callers from
  // entering the queue while NetInfo.fetch() is still resolving.
  if (syncInProgress) {
    console.log('[FloodLens sync] Sync already running; skipping duplicate trigger.');
    return;
  }

  syncInProgress = true;

  try {
    const network = await NetInfo.fetch();

    // Local-network access can work without public internet. Only stop when
    // Android explicitly reports that there is no active network connection.
    if (!network.isConnected) {
      console.log('[FloodLens sync] No active network connection.');
      return;
    }

    const pending = await getPendingReports();
    console.log(
      `[FloodLens sync] ${pending.length} queued report(s) eligible for retry.`
    );

    for (const item of pending) {
      const latestNetwork = await NetInfo.fetch();
      if (!latestNetwork.isConnected) {
        console.log('[FloodLens sync] Network disconnected; pausing queue.');
        break;
      }

      console.log(
        `[FloodLens sync] Starting ${item.client_id}; photo=${Boolean(item.photo_uri)}`
      );
      await uploadOneReport(item);
    }
  } catch (error) {
    console.error('[FloodLens sync] Queue processing error:', error);
  } finally {
    syncInProgress = false;
  }
}

export function watchNetworkAndSync(): () => void {
  void syncPendingReports();

  return NetInfo.addEventListener(state => {
    if (state.isConnected) {
      console.log('[FloodLens sync] Network available; retrying queue.');
      void syncPendingReports();
    }
  });
}
