import { useCallback, useEffect, useState } from 'react';
import {
  getQueuedWebReports,
  retryWebReport,
  syncPendingWebReports,
  type QueuedWebReport,
} from './lib/offline-queue';

function OfflineQueue() {
  const [reports, setReports] = useState<QueuedWebReport[]>([]);
  const [expanded, setExpanded] = useState(false);
  const [busyId, setBusyId] = useState('');
  const [message, setMessage] = useState('');
  const [isOnline, setIsOnline] = useState(navigator.onLine);

  const refresh = useCallback(async () => {
    try {
      setReports(await getQueuedWebReports());
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Could not read the offline queue.');
    }
  }, []);

  useEffect(() => {
    void refresh();

    const handleOnline = () => {
      setIsOnline(true);
      void syncPendingWebReports().finally(refresh);
    };
    const handleOffline = () => setIsOnline(false);
    const handleFocus = () => {
      setIsOnline(navigator.onLine);
      void refresh();
    };

    window.addEventListener('online', handleOnline);
    window.addEventListener('offline', handleOffline);
    window.addEventListener('focus', handleFocus);

    const interval = window.setInterval(() => {
      void refresh();
    }, 5000);

    return () => {
      window.removeEventListener('online', handleOnline);
      window.removeEventListener('offline', handleOffline);
      window.removeEventListener('focus', handleFocus);
      window.clearInterval(interval);
    };
  }, [refresh]);

  const pendingCount = reports.filter((item) => item.status === 'PENDING' || item.status === 'FAILED').length;
  const syncingCount = reports.filter((item) => item.status === 'SYNCING').length;
  const syncedCount = reports.filter((item) => item.status === 'SYNCED').length;

  async function retryAll() {
    setMessage('');
    await syncPendingWebReports();
    await refresh();
  }

  async function retryOne(clientId: string) {
    setBusyId(clientId);
    setMessage('');
    try {
      await retryWebReport(clientId);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : 'Retry failed.');
    } finally {
      setBusyId('');
      await refresh();
    }
  }

  return (
    <section className="web-offline-queue">
      <div className="web-queue-heading">
        <div>
          <p className="eyebrow">BROWSER STORAGE</p>
          <h3>Offline reports & sync status</h3>
          <p className="web-queue-subtitle">
            Reports are stored in this browser until the server confirms receipt.
          </p>
        </div>
        <button className="web-queue-toggle" onClick={() => setExpanded((value) => !value)}>
          {expanded ? 'Hide details' : 'View queue'} ({reports.length})
        </button>
      </div>

      <div className="web-queue-stats">
        <div><strong>{pendingCount}</strong><span>Pending / failed</span></div>
        <div><strong>{syncingCount}</strong><span>Syncing</span></div>
        <div><strong>{syncedCount}</strong><span>Synced</span></div>
        <button className="web-queue-retry-all" onClick={retryAll} disabled={!isOnline || pendingCount === 0}>
          Sync pending reports
        </button>
      </div>

      {!isOnline && (
        <p className="web-queue-offline" role="status">You are offline. New reports will be saved on this device.</p>
      )}
      {message && <p className="web-queue-message" role="alert">{message}</p>}

      {expanded && (
        <div className="web-queue-list">
          {reports.length === 0 ? (
            <p className="empty-state">No reports have been stored in this browser queue.</p>
          ) : reports.map((report) => (
            <article className="web-queue-item" key={report.client_id}>
              <div className="web-queue-item-top">
                <strong>{report.server_reference || `LOCAL-${report.client_id.slice(0, 8).toUpperCase()}`}</strong>
                <span className={`web-queue-status ${report.status.toLowerCase()}`}>{report.status}</span>
              </div>
              <p>{report.payload.district} · {report.payload.severity} · {report.photo ? 'Photo attached' : 'No photo'}</p>
              <small>Saved {new Date(report.created_at).toLocaleString()}</small>
              {report.last_error && <p className="web-queue-error">{report.last_error}</p>}
              {(report.status === 'FAILED' || report.status === 'PENDING') && (
                <button
                  className="web-queue-retry-one"
                  onClick={() => void retryOne(report.client_id)}
                  disabled={!isOnline || busyId === report.client_id}
                >
                  {busyId === report.client_id ? 'Retrying...' : 'Retry upload'}
                </button>
              )}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}

export default OfflineQueue;
