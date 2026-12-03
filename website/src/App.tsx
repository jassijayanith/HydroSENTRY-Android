
import { useEffect, useMemo, useRef, useState } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import './App.css';
import Admin from './Admin';
import { API_BASE_URL } from './lib/api';
import ReportForm from './ReportForm';
import OfflineQueue from './OfflineQueue';
import { syncPendingWebReports } from './lib/offline-queue';

interface FloodReport {
  reference: string;
  district: string;
  location_name: string | null;
  latitude: number | null;
  longitude: number | null;
  severity: 'Low' | 'Moderate' | 'Severe';
  description: string;
  verification_status: string;
  ai_classification: string;
  created_at: string;
}

const severityColors: Record<string, string> = {
  Low: '#2697d4',
  Moderate: '#e6a23c',
  Severe: '#e05252',
};

function escapeHtml(value: string | null | undefined): string {
  return String(value ?? '').replace(/[&<>"']/g, (char) => {
    const entities: Record<string, string> = {
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;',
    };
    return entities[char];
  });
}

function PublicApp() {
  const mapElement = useRef<HTMLDivElement>(null);
  const mapInstance = useRef<L.Map | null>(null);
  const markerLayer = useRef<L.LayerGroup | null>(null);

  const [reports, setReports] = useState<FloodReport[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [districtFilter, setDistrictFilter] = useState('All');
  const [severityFilter, setSeverityFilter] = useState('All');
  const [lastUpdated, setLastUpdated] = useState('');
  const [backendOnline, setBackendOnline] = useState(false);
  const [reportFormOpen, setReportFormOpen] = useState(false);
  const [installPanelOpen, setInstallPanelOpen] = useState(false);

  async function loadReports() {
    setLoading(true);
    setError('');

    try {
      const response = await fetch(`${API_BASE_URL}/api/reports`);

      if (!response.ok) {
        throw new Error(`Server returned HTTP ${response.status}`);
      }

      const data: FloodReport[] = await response.json();
      setReports(data);
      setBackendOnline(true);
      setLastUpdated(new Date().toLocaleTimeString());
    } catch (err) {
      setBackendOnline(false);
      setError(
        err instanceof Error
          ? err.message
          : 'Unable to connect to the backend.'
      );
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadReports();
    void syncPendingWebReports();
  }, []);

  // Initialize the map once.
  useEffect(() => {
    if (!mapElement.current || mapInstance.current) return;

    const map = L.map(mapElement.current).setView([7.73, 81.69], 11);

    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap contributors',
    }).addTo(map);

    mapInstance.current = map;
    markerLayer.current = L.layerGroup().addTo(map);

    return () => {
      map.remove();
      mapInstance.current = null;
      markerLayer.current = null;
    };
  }, []);

  const districts = useMemo(
    () => ['All', ...Array.from(new Set(reports.map((r) => r.district))).sort()],
    [reports]
  );

  const filteredReports = useMemo(
    () =>
      reports.filter((report) => {
        const districtMatches =
          districtFilter === 'All' || report.district === districtFilter;
        const severityMatches =
          severityFilter === 'All' || report.severity === severityFilter;

        return districtMatches && severityMatches;
      }),
    [reports, districtFilter, severityFilter]
  );

  // Update map markers when reports or filters change.
  useEffect(() => {
    const map = mapInstance.current;
    const layer = markerLayer.current;

    if (!map || !layer) return;

    layer.clearLayers();

    const locatedReports = filteredReports.filter(
      (report) =>
        typeof report.latitude === 'number' &&
        typeof report.longitude === 'number'
    );

    locatedReports.forEach((report) => {
      const color = severityColors[report.severity] ?? '#777777';

      const marker = L.circleMarker(
        [report.latitude!, report.longitude!],
        {
          radius: 9,
          color: '#ffffff',
          weight: 2,
          fillColor: color,
          fillOpacity: 0.95,
        }
      );

      const popup = `
        <div class="map-popup">
          <strong>${escapeHtml(report.reference)}</strong>
          <p><b>District:</b> ${escapeHtml(report.district)}</p>
          <p><b>Location:</b> ${escapeHtml(report.location_name || 'Not specified')}</p>
          <p><b>Severity:</b> ${escapeHtml(report.severity)}</p>
          <p><b>Verification:</b> ${escapeHtml(report.verification_status)}</p>
          <p><b>AI status:</b> ${escapeHtml(report.ai_classification)}</p>
          <p>${escapeHtml(report.description)}</p>
        </div>
      `;

      marker.bindPopup(popup);
      marker.addTo(layer);
    });

    if (locatedReports.length > 0) {
      const bounds = L.latLngBounds(
        locatedReports.map((report) => [
          report.latitude!,
          report.longitude!,
        ])
      );

      map.fitBounds(bounds, { padding: [40, 40], maxZoom: 14 });
    } else {
      map.setView([7.73, 81.69], 11);
    }
  }, [filteredReports]);

  const severeCount = reports.filter(
    (report) => report.severity === 'Severe'
  ).length;

  const unverifiedCount = reports.filter(
    (report) => report.verification_status === 'UNVERIFIED'
  ).length;

  return (
    <main className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-icon">🌊</div>
          <div>
            <h1>HYDROSENTRY</h1>
            <p>INTELLIGENT FLOOD MONITORING</p>
          </div>
        </div>

        <a className="hs-admin-entry" href="/admin">Admin Login</a>

        <div className={`connection-status ${backendOnline ? 'online' : 'offline'}`}>
          <span className="status-dot"></span>
          {backendOnline ? 'Backend connected' : 'Backend unavailable'}
        </div>
      </header>

      <section className="intro">
        <div>
          <p className="eyebrow">SRI LANKA · COMMUNITY MONITORING</p>
          <h2>Community Flood Map</h2>
          <p className="intro-text">
            Explore flood reports submitted by community members.
            Help your community stay informed.
          </p>
        </div>

        <div className="intro-actions">
          <button
            className="submit-report-button"
            onClick={() => setReportFormOpen(true)}
          >
            + Report a flood
          </button>
          <button
            className="refresh-button"
            onClick={loadReports}
            disabled={loading}
          >
            {loading ? 'Loading...' : '↻ Refresh reports'}
          </button>
        </div>
      </section>

      <OfflineQueue />

      <section className="notice">
        <span className="notice-icon">ℹ</span>
        <div>
          <strong>Important information</strong>
          <p>
            These are community-submitted reports. They are not official
            government warnings. Reports remain unverified until reviewed
            by an authorized administrator.
          </p>
        </div>
      </section>

      <section className="stats-grid">
        <div className="stat-card">
          <span className="stat-label">Total reports</span>
          <strong>{reports.length}</strong>
          <span className="stat-description">Community submissions</span>
        </div>

        <div className="stat-card">
          <span className="stat-label">Unverified</span>
          <strong>{unverifiedCount}</strong>
          <span className="stat-description">Awaiting administrator review</span>
        </div>

        <div className="stat-card">
          <span className="stat-label">Severe reports</span>
          <strong className="severe-number">{severeCount}</strong>
          <span className="stat-description">Community-reported severity</span>
        </div>
      </section>

      <section className="map-section">
        <div className="section-heading">
          <div>
            <h3>Live community map</h3>
            <p>Geographical locations of submitted reports</p>
          </div>
          <span className="report-count">
            {filteredReports.length} reports shown
          </span>
        </div>

        <div className="filters">
          <label>
            District
            <select
              value={districtFilter}
              onChange={(event) => setDistrictFilter(event.target.value)}
            >
              {districts.map((district) => (
                <option key={district} value={district}>
                  {district === 'All' ? 'All districts' : district}
                </option>
              ))}
            </select>
          </label>

          <label>
            Severity
            <select
              value={severityFilter}
              onChange={(event) => setSeverityFilter(event.target.value)}
            >
              <option value="All">All levels</option>
              <option value="Low">Low</option>
              <option value="Moderate">Moderate</option>
              <option value="Severe">Severe</option>
            </select>
          </label>
        </div>

        {error && (
          <div className="error-message">
            <strong>Backend connection error</strong>
            <p>{error}</p>
            <p>Check that the FastAPI server is running on port 8000.</p>
            <button onClick={loadReports}>Try again</button>
          </div>
        )}

        <div className="map-container" ref={mapElement}></div>

        <div className="map-legend">
          <span><i className="legend-dot low"></i> Low</span>
          <span><i className="legend-dot moderate"></i> Moderate</span>
          <span><i className="legend-dot severe"></i> Severe</span>
        </div>
      </section>

      <section className="reports-section">
        <div className="section-heading">
          <div>
            <h3>Recent community reports</h3>
            <p>Reports received by the HYDROSENTRY platform</p>
          </div>
          {lastUpdated && (
            <span className="updated-time">Updated {lastUpdated}</span>
          )}
        </div>

        {loading && reports.length === 0 ? (
          <p className="empty-state">Loading community reports...</p>
        ) : filteredReports.length === 0 ? (
          <p className="empty-state">
            No reports match the selected filters.
          </p>
        ) : (
          <div className="report-list">
            {filteredReports.map((report) => (
              <article className="report-card" key={report.reference}>
                <div className="report-card-top">
                  <strong>{report.reference}</strong>
                  <span className={`severity-tag ${report.severity.toLowerCase()}`}>
                    {report.severity}
                  </span>
                </div>

                <h4>{report.location_name || 'Location not specified'}</h4>
                <p className="report-district">{report.district} District</p>
                <p className="report-description">{report.description}</p>

                <div className="report-meta">
                  <span>Verification: {report.verification_status}</span>
                  <span>AI: {report.ai_classification}</span>
                </div>

                <time>
                  {new Date(report.created_at).toLocaleString()}
                </time>
              </article>
            ))}
          </div>
        )}
      </section>

      <div className="hs-install-widget">
        {installPanelOpen && (
          <section className="hs-install-panel" role="dialog" aria-label="Install HydroSentry Android app">
            <button className="hs-install-close" onClick={() => setInstallPanelOpen(false)} aria-label="Close install panel">×</button>
            <p className="hs-install-kicker">HYDROSENTRY MOBILE</p>
            <h3>Get the Android app</h3>
            <p className="hs-install-copy">Scan this code with another device, or tap the download button on this phone.</p>
            <img
              className="hs-install-qr"
              src="https://api.qrserver.com/v1/create-qr-code/?size=220x220&data=https%3A%2F%2Fgithub.com%2Fjassijayanith%2FHydroSENTRY-Android%2Freleases%2Flatest"
              alt="QR code to download the latest HydroSentry Android release"
              width="180"
              height="180"
            />
            <a className="hs-install-download" href="https://github.com/jassijayanith/HydroSENTRY-Android/releases/latest" target="_blank" rel="noreferrer">
              Download APK
            </a>
            <small>After downloading, open the APK and allow installation from your browser when Android asks.</small>
          </section>
        )}
        <button className="hs-install-fab" onClick={() => setInstallPanelOpen((open) => !open)} aria-expanded={installPanelOpen}>
          <span aria-hidden="true">▣</span> Install App
        </button>
      </div>

      {reportFormOpen && (
        <ReportForm
          onClose={() => setReportFormOpen(false)}
          onSubmitted={() => {
            setReportFormOpen(false);
            void loadReports();
          }}
        />
      )}

      <footer>
        <strong>HYDROSENTRY</strong>
        <p>Community information for flood awareness and response.</p>
        <p>Map data © OpenStreetMap contributors.</p>
      </footer>
    </main>
  );
}

// Route between the public map and administrator dashboard.
function App() {
  if (window.location.pathname.startsWith('/admin')) {
    return <Admin />;
  }

  return <PublicApp />;
}

export default App;
