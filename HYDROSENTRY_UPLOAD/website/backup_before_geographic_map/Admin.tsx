
import { useCallback, useEffect, useState } from 'react';
import './Admin.css';
import { API_BASE_URL } from './lib/api';

interface Report {
  reference: string;
  reporter_type: string;
  reporter_name: string | null;
  phone: string | null;
  district: string;
  location_name: string | null;
  latitude: number | null;
  longitude: number | null;
  location_method: string;
  severity: string;
  description: string;
  verification_status: string;
  ai_classification: string;
  created_at: string;
  review_notes: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
}

interface AuditEntry {
  reference: string;
  admin_username: string;
  action: string;
  previous_status: string;
  new_status: string;
  notes: string | null;
  created_at: string;
}

function Admin() {
  const [token, setToken] = useState(
    () => sessionStorage.getItem('floodlens_admin_token') || ''
  );
  const [username, setUsername] = useState('admin');
  const [password, setPassword] = useState('');
  const [reports, setReports] = useState<Report[]>([]);
  const [analyticsReports, setAnalyticsReports] = useState<Report[]>([]);
  const [analyticsPeriod, setAnalyticsPeriod] = useState<'7' | '30' | '90' | 'all'>('30');
  const [analyticsLoading, setAnalyticsLoading] = useState(false);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [activeTab, setActiveTab] = useState<'reports' | 'audit' | 'analytics'>('reports');

  const logout = useCallback(() => {
    sessionStorage.removeItem('floodlens_admin_token');
    setToken('');
    setReports([]);
    setAnalyticsReports([]);
    setAudit([]);
    setPassword('');
    setMessage('');
    setError('');
  }, []);

  async function login(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoading(true);
    setError('');

    try {
      const response = await fetch(`${API_BASE_URL}/api/admin/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || 'Login failed.');
      }

      sessionStorage.setItem('floodlens_admin_token', data.access_token);
      setToken(data.access_token);
      setPassword('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to log in.');
    } finally {
      setLoading(false);
    }
  }

  const authorizedFetch = useCallback(
    async (path: string, options: RequestInit = {}) => {
      const response = await fetch(`${API_BASE_URL}${path}`, {
        ...options,
        headers: {
          ...(options.headers || {}),
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
      });

      if (response.status === 401) {
        logout();
        throw new Error('Your administrator session expired. Please log in again.');
      }

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || 'Request failed.');
      }

      return data;
    },
    [token, logout]
  );

  const loadReports = useCallback(async () => {
    if (!token) return;

    setLoading(true);
    setError('');

    try {
      const query =
        statusFilter === 'ALL' ? '' : `?status=${statusFilter}`;

      const data = await authorizedFetch(
        `/api/admin/reports${query}`
      );

      setReports(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load reports.');
    } finally {
      setLoading(false);
    }
  }, [token, statusFilter, authorizedFetch]);

  const loadAnalytics = useCallback(async () => {
    if (!token) return;

    setAnalyticsLoading(true);
    try {
      // The backend currently supports up to 500 admin-visible reports per request.
      const data = await authorizedFetch('/api/admin/reports?limit=500');
      setAnalyticsReports(Array.isArray(data) ? data : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load analytics data.');
    } finally {
      setAnalyticsLoading(false);
    }
  }, [token, authorizedFetch]);

  const loadAudit = useCallback(async () => {
    if (!token) return;

    try {
      const data = await authorizedFetch('/api/admin/audit');
      setAudit(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load audit history.');
    }
  }, [token, authorizedFetch]);

  useEffect(() => {
    if (token) loadReports();
  }, [token, loadReports]);

  useEffect(() => {
    if (token && activeTab === 'audit') loadAudit();
    if (token && activeTab === 'analytics') loadAnalytics();
  }, [token, activeTab, loadAudit, loadAnalytics]);

  async function reviewReport(
    reference: string,
    status: 'VERIFIED' | 'REJECTED' | 'UNVERIFIED'
  ) {
    const reviewNotes = notes[reference]?.trim() || '';

    if (status !== 'UNVERIFIED' && !reviewNotes) {
      setError('Please enter review notes before approving or rejecting a report.');
      return;
    }

    const confirmation = window.confirm(
      `Change report ${reference} to ${status}?`
    );

    if (!confirmation) return;

    setLoading(true);
    setError('');
    setMessage('');

    try {
      await authorizedFetch(
        `/api/admin/reports/${encodeURIComponent(reference)}/verification`,
        {
          method: 'PATCH',
          body: JSON.stringify({
            status,
            notes: reviewNotes || null,
          }),
        }
      );

      setMessage(`${reference} updated to ${status}.`);
      await loadReports();

      if (activeTab === 'audit') {
        await loadAudit();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Review failed.');
    } finally {
      setLoading(false);
    }
  }

  const unverified = reports.filter(
    (report) => report.verification_status === 'UNVERIFIED'
  ).length;

  const verified = reports.filter(
    (report) => report.verification_status === 'VERIFIED'
  ).length;

  const rejected = reports.filter(
    (report) => report.verification_status === 'REJECTED'
  ).length;

  const analyticsCutoff = (() => {
    if (analyticsPeriod === 'all') return null;
    const date = new Date();
    date.setHours(0, 0, 0, 0);
    date.setDate(date.getDate() - (Number(analyticsPeriod) - 1));
    return date;
  })();

  const periodReports = analyticsReports.filter((report) => {
    const timestamp = new Date(report.created_at).getTime();
    if (!Number.isFinite(timestamp)) return false;
    return !analyticsCutoff || timestamp >= analyticsCutoff.getTime();
  });

  const countBy = (items: Report[], selector: (item: Report) => string) => {
    const counts = new Map<string, number>();
    items.forEach((item) => {
      const key = selector(item) || 'Not specified';
      counts.set(key, (counts.get(key) || 0) + 1);
    });
    return Array.from(counts.entries()).sort((a, b) => b[1] - a[1]);
  };

  const severityAnalytics = ['Severe', 'Moderate', 'Low'].map((severity) => ({
    label: severity,
    value: periodReports.filter((report) => report.severity === severity).length,
  }));
  const verificationAnalytics = ['UNVERIFIED', 'VERIFIED', 'REJECTED'].map((status) => ({
    label: status,
    value: periodReports.filter((report) => report.verification_status === status).length,
  }));
  const districtAnalytics = countBy(periodReports, (report) => report.district).slice(0, 8);
  const peakDistrict = districtAnalytics[0];
  const locatedReports = periodReports.filter(
    (report) => report.latitude !== null && report.longitude !== null
  ).length;

  const timelineAnalytics = (() => {
    const days: { key: string; label: string; value: number }[] = [];
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    for (let offset = 13; offset >= 0; offset -= 1) {
      const day = new Date(today);
      day.setDate(today.getDate() - offset);
      const key = `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, '0')}-${String(day.getDate()).padStart(2, '0')}`;
      days.push({ key, label: day.toLocaleDateString(undefined, { day: 'numeric', month: 'short' }), value: 0 });
    }
    const lookup = new Map(days.map((day) => [day.key, day]));
    periodReports.forEach((report) => {
      const date = new Date(report.created_at);
      if (!Number.isFinite(date.getTime())) return;
      const key = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
      const day = lookup.get(key);
      if (day) day.value += 1;
    });
    return days;
  })();

  function exportAnalyticsCsv() {
    const rows = [
      ['FloodLens AI analytics summary', 'Value'],
      ['Selected period', analyticsPeriod === 'all' ? 'All returned records' : `Last ${analyticsPeriod} days`],
      ['Records analysed', String(periodReports.length)],
      ['Severe reports', String(severityAnalytics[0].value)],
      ['Moderate reports', String(severityAnalytics[1].value)],
      ['Low reports', String(severityAnalytics[2].value)],
      ['Unverified reports', String(verificationAnalytics[0].value)],
      ['Verified reports', String(verificationAnalytics[1].value)],
      ['Rejected reports', String(verificationAnalytics[2].value)],
      ['Reports with coordinates', String(locatedReports)],
      ['Top reporting district', peakDistrict?.[0] || 'No data'],
      ['Top district report count', String(peakDistrict?.[1] || 0)],
      [],
      ['District', 'Reports'],
      ...districtAnalytics.map(([district, value]) => [district, String(value)]),
      [],
      ['Date', 'Reports'],
      ...timelineAnalytics.map((day) => [day.key, String(day.value)]),
    ];
    const csv = rows.map((row) => row.map((cell) => `"${String(cell ?? '').replace(/"/g, '""')}"`).join(',')).join('\r\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `floodlens-analytics-${new Date().toISOString().slice(0, 10)}.csv`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  if (!token) {
    return (
      <main className="admin-login-page">
        <form className="login-card" onSubmit={login}>
          <div className="admin-logo">🌊</div>
          <p className="admin-eyebrow">FLOODLENS AI</p>
          <h1>Administrator Login</h1>
          <p className="login-description">
            Sign in to review and manage community flood reports.
          </p>

          {error && <div className="admin-error">{error}</div>}

          <label>
            Username
            <input
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="username"
              required
            />
          </label>

          <label>
            Password
            <input
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete="current-password"
              required
            />
          </label>

          <button className="admin-primary login-submit" disabled={loading}>
            {loading ? 'Signing in...' : 'Sign in securely'}
          </button>

          <p className="login-footnote">
            Authorized administrators only.
          </p>
          <a href="/">← Return to community map</a>
        </form>
      </main>
    );
  }

  return (
    <main className="admin-page">
      <header className="admin-topbar">
        <div className="admin-brand">
          <span className="admin-brand-icon">🌊</span>
          <div>
            <strong>FloodLens AI</strong>
            <small>Administration Centre</small>
          </div>
        </div>

        <div className="admin-top-actions">
          <span className="admin-user">Administrator: {username}</span>
          <button className="admin-logout" onClick={logout}>Log out</button>
        </div>
      </header>

      <section className="admin-content">
        <div className="admin-heading">
          <div>
            <p className="admin-eyebrow">CONTROL CENTRE</p>
            <h1>Report Management</h1>
            <p>Review community submissions and record decisions.</p>
          </div>
          <button
            className="admin-primary"
            onClick={loadReports}
            disabled={loading}
          >
            ↻ Refresh
          </button>
        </div>

        <div className="admin-warning">
          <strong>Review responsibly</strong>
          <p>
            Verification indicates an administrator's review of a community
            submission. It does not make the report an official government
            warning or independently confirm flood conditions.
          </p>
        </div>

        {error && <div className="admin-error">{error}</div>}
        {message && <div className="admin-success">{message}</div>}

        <section className="admin-stat-grid">
          <div className="admin-stat">
            <span>Reports loaded</span>
            <strong>{reports.length}</strong>
          </div>
          <div className="admin-stat">
            <span>Unverified</span>
            <strong>{unverified}</strong>
          </div>
          <div className="admin-stat">
            <span>Verified</span>
            <strong>{verified}</strong>
          </div>
          <div className="admin-stat">
            <span>Rejected</span>
            <strong>{rejected}</strong>
          </div>
        </section>

        <div className="admin-tabs">
          <button
            className={activeTab === 'reports' ? 'active' : ''}
            onClick={() => setActiveTab('reports')}
          >
            Report queue
          </button>
          <button
            className={activeTab === 'audit' ? 'active' : ''}
            onClick={() => setActiveTab('audit')}
          >
            Audit history
          </button>
          <button
            className={activeTab === 'analytics' ? 'active' : ''}
            onClick={() => setActiveTab('analytics')}
          >
            Flood analytics
          </button>
        </div>

        {activeTab === 'reports' && (
          <>
            <div className="admin-filter">
              <label>
                Filter reports
                <select
                  value={statusFilter}
                  onChange={(event) => setStatusFilter(event.target.value)}
                >
                  <option value="ALL">All statuses</option>
                  <option value="UNVERIFIED">Unverified</option>
                  <option value="VERIFIED">Verified</option>
                  <option value="REJECTED">Rejected</option>
                </select>
              </label>
              <span>{reports.length} records in this view</span>
            </div>

            {loading && <p className="admin-empty">Loading reports...</p>}

            {!loading && reports.length === 0 && (
              <p className="admin-empty">No reports found for this filter.</p>
            )}

            <div className="admin-report-list">
              {reports.map((report) => (
                <article className="admin-report" key={report.reference}>
                  <div className="admin-report-heading">
                    <div>
                      <span className="admin-reference">{report.reference}</span>
                      <h2>{report.location_name || 'Location not specified'}</h2>
                      <p>{report.district} District · {report.severity} severity</p>
                    </div>
                    <span className={`admin-status ${report.verification_status.toLowerCase()}`}>
                      {report.verification_status}
                    </span>
                  </div>

                  <p className="admin-description">{report.description}</p>

                  <div className="admin-detail-grid">
                    <div>
                      <span>Reporter type</span>
                      <strong>{report.reporter_type}</strong>
                    </div>
                    <div>
                      <span>Reporter name</span>
                      <strong>{report.reporter_name || 'Not supplied'}</strong>
                    </div>
                    <div>
                      <span>Phone</span>
                      <strong>{report.phone || 'Not supplied'}</strong>
                    </div>
                    <div>
                      <span>Location method</span>
                      <strong>{report.location_method}</strong>
                    </div>
                    <div>
                      <span>Coordinates</span>
                      <strong>
                        {report.latitude !== null && report.longitude !== null
                          ? `${report.latitude.toFixed(5)}, ${report.longitude.toFixed(5)}`
                          : 'Not available'}
                      </strong>
                    </div>
                    <div>
                      <span>AI classification</span>
                      <strong>{report.ai_classification}</strong>
                    </div>
                    <div>
                      <span>Submitted</span>
                      <strong>{new Date(report.created_at).toLocaleString()}</strong>
                    </div>
                    <div>
                      <span>Previously reviewed by</span>
                      <strong>{report.reviewed_by || 'Not reviewed'}</strong>
                    </div>
                  </div>

                  {report.latitude !== null && report.longitude !== null && (
                    <a
                      className="admin-map-link"
                      href={`https://www.openstreetmap.org/?mlat=${report.latitude}&mlon=${report.longitude}#map=16/${report.latitude}/${report.longitude}`}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Open report location in OpenStreetMap ↗
                    </a>
                  )}

                  {report.review_notes && (
                    <div className="previous-notes">
                      <strong>Previous review notes</strong>
                      <p>{report.review_notes}</p>
                    </div>
                  )}

                  <label className="review-notes-label">
                    Administrator review notes
                    <textarea
                      value={notes[report.reference] || ''}
                      onChange={(event) =>
                        setNotes((current) => ({
                          ...current,
                          [report.reference]: event.target.value,
                        }))
                      }
                      placeholder="Record the evidence reviewed and reason for your decision..."
                      maxLength={1000}
                      rows={3}
                    />
                  </label>

                  <div className="review-actions">
                    <button
                      className="verify-button"
                      disabled={loading}
                      onClick={() => reviewReport(report.reference, 'VERIFIED')}
                    >
                      ✓ Verify report
                    </button>
                    <button
                      className="reject-button"
                      disabled={loading}
                      onClick={() => reviewReport(report.reference, 'REJECTED')}
                    >
                      ✕ Reject report
                    </button>
                    {report.verification_status !== 'UNVERIFIED' && (
                      <button
                        className="reset-button"
                        disabled={loading}
                        onClick={() => reviewReport(report.reference, 'UNVERIFIED')}
                      >
                        Reset to unverified
                      </button>
                    )}
                  </div>
                </article>
              ))}
            </div>
          </>
        )}

        {activeTab === 'analytics' && (
          <section className="analytics-panel">
            <div className="analytics-toolbar">
              <div>
                <h2>Flood intelligence overview</h2>
                <p>Administrative analysis of community-submitted reports.</p>
              </div>
              <div className="analytics-actions">
                <label>
                  Reporting period
                  <select value={analyticsPeriod} onChange={(event) => setAnalyticsPeriod(event.target.value as '7' | '30' | '90' | 'all')}>
                    <option value="7">Last 7 days</option>
                    <option value="30">Last 30 days</option>
                    <option value="90">Last 90 days</option>
                    <option value="all">All returned records</option>
                  </select>
                </label>
                <button className="admin-primary" onClick={loadAnalytics} disabled={analyticsLoading}>
                  {analyticsLoading ? 'Refreshing...' : '↻ Refresh analytics'}
                </button>
                <button className="analytics-export" onClick={exportAnalyticsCsv} disabled={periodReports.length === 0}>
                  Export CSV
                </button>
              </div>
            </div>

            <div className="analytics-data-note">
              This dashboard analyses up to 500 most recent reports returned by the current backend API. Period filters apply to those returned records; they do not imply a complete historical database count.
            </div>

            {analyticsLoading && analyticsReports.length === 0 ? (
              <p className="admin-empty">Loading analytics data...</p>
            ) : analyticsReports.length === 0 ? (
              <p className="admin-empty">No report data is available for analysis yet.</p>
            ) : (
              <>
                <div className="analytics-kpis">
                  <article><span>Reports in period</span><strong>{periodReports.length}</strong><small>Community submissions</small></article>
                  <article><span>Severe reports</span><strong className="analytics-severe">{severityAnalytics[0].value}</strong><small>Reported severity level</small></article>
                  <article><span>Awaiting review</span><strong>{verificationAnalytics[0].value}</strong><small>Unverified submissions</small></article>
                  <article><span>With GPS coordinates</span><strong>{locatedReports}</strong><small>{periodReports.length ? Math.round((locatedReports / periodReports.length) * 100) : 0}% of reports in period</small></article>
                </div>

                <div className="analytics-grid">
                  <article className="analytics-card">
                    <div className="analytics-card-heading"><h3>Severity distribution</h3><span>Reports by level</span></div>
                    <div className="analytics-bars severity-bars">
                      {severityAnalytics.map((item) => (
                        <div className="analytics-bar-row" key={item.label}>
                          <span>{item.label}</span>
                          <div className="analytics-bar-track"><i style={{ width: `${periodReports.length ? (item.value / periodReports.length) * 100 : 0}%` }} /></div>
                          <strong>{item.value}</strong>
                        </div>
                      ))}
                    </div>
                  </article>

                  <article className="analytics-card">
                    <div className="analytics-card-heading"><h3>Verification status</h3><span>Administrator review</span></div>
                    <div className="analytics-bars verification-bars">
                      {verificationAnalytics.map((item) => (
                        <div className="analytics-bar-row" key={item.label}>
                          <span>{item.label === 'UNVERIFIED' ? 'Unverified' : item.label === 'VERIFIED' ? 'Verified' : 'Rejected'}</span>
                          <div className="analytics-bar-track"><i style={{ width: `${periodReports.length ? (item.value / periodReports.length) * 100 : 0}%` }} /></div>
                          <strong>{item.value}</strong>
                        </div>
                      ))}
                    </div>
                  </article>

                  <article className="analytics-card analytics-wide">
                    <div className="analytics-card-heading"><h3>14-day incident timeline</h3><span>Daily submissions</span></div>
                    <div className="timeline-chart">
                      {timelineAnalytics.map((day) => {
                        const max = Math.max(1, ...timelineAnalytics.map((item) => item.value));
                        return (
                          <div className="timeline-column" key={day.key} title={`${day.key}: ${day.value} reports`}>
                            <strong>{day.value || ''}</strong>
                            <div className="timeline-track"><i style={{ height: `${day.value ? Math.max(5, (day.value / max) * 100) : 0}%` }} /></div>
                            <span>{day.label}</span>
                          </div>
                        );
                      })}
                    </div>
                  </article>

                  <article className="analytics-card analytics-wide">
                    <div className="analytics-card-heading"><h3>District report ranking</h3><span>Top 8 districts in selected period</span></div>
                    {districtAnalytics.length === 0 ? <p className="analytics-empty">No district data in this period.</p> : (
                      <div className="analytics-bars district-bars">
                        {districtAnalytics.map(([district, value]) => (
                          <div className="analytics-bar-row" key={district}>
                            <span>{district}</span>
                            <div className="analytics-bar-track"><i style={{ width: `${(value / Math.max(1, districtAnalytics[0][1])) * 100}%` }} /></div>
                            <strong>{value}</strong>
                          </div>
                        ))}
                      </div>
                    )}
                    {peakDistrict && <p className="analytics-insight">Highest report volume in this selection: <strong>{peakDistrict[0]}</strong> ({peakDistrict[1]} reports).</p>}
                  </article>
                </div>
              </>
            )}
          </section>
        )}

        {activeTab === 'audit' && (
          <section className="audit-list">
            <div className="audit-heading">
              <h2>Administrator audit history</h2>
              <button className="admin-primary" onClick={loadAudit}>
                Refresh history
              </button>
            </div>

            {audit.length === 0 ? (
              <p className="admin-empty">
                No administrator review actions have been recorded yet.
              </p>
            ) : (
              audit.map((entry, index) => (
                <article className="audit-entry" key={`${entry.reference}-${entry.created_at}-${index}`}>
                  <strong>{entry.reference}</strong>
                  <p>
                    {entry.previous_status} → {entry.new_status}
                  </p>
                  <p>Administrator: {entry.admin_username}</p>
                  {entry.notes && <p>Notes: {entry.notes}</p>}
                  <time>{new Date(entry.created_at).toLocaleString()}</time>
                </article>
              ))
            )}
          </section>
        )}

        <footer className="admin-footer">
          FloodLens AI · Administrator workspace · Community reports are not official warnings.
        </footer>
      </section>
    </main>
  );
}

export default Admin;
