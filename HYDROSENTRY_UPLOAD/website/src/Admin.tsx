
import { useCallback, useEffect, useRef, useState } from 'react';
import * as L from 'leaflet';
import 'leaflet/dist/leaflet.css';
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
  photo_url?: string | null;
  created_at: string;
  review_notes: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  ai_analysis?: any | null;
  ai_analysis_created_at?: string | null;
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


interface IntelligenceAlert {
  id: number;
  district: string;
  alert_type: string;
  level: 'CRITICAL' | 'ELEVATED' | 'WATCH' | 'NORMAL';
  title: string;
  message: string;
  report_count: number;
  severe_count: number;
  window_hours: number;
  created_at: string;
  status: 'OPEN' | 'ACKNOWLEDGED';
  acknowledged_by: string | null;
  acknowledged_at: string | null;
}

interface DistrictIntelligence {
  district: string;
  total: number;
  severe: number;
  moderate: number;
  low: number;
  unverified: number;
  verified: number;
  previous_total: number;
  change: number;
  level: 'CRITICAL' | 'ELEVATED' | 'WATCH' | 'NORMAL';
}

interface NotificationItem {
  id: number;
  alert_id: number | null;
  notification_type: string;
  recipient: string;
  subject: string;
  status: 'PENDING' | 'SENDING' | 'SENT' | 'SUBMITTED' | 'FAILED';
  attempts: number;
  last_error: string | null;
  created_at: string;
  sent_at: string | null;
  priority?: 'NORMAL' | 'HIGH';
  next_attempt_at?: string | null;
  last_attempt_at?: string | null;
  provider_message_id?: string | null;
  provider_status?: string | null;
}

interface NotificationData {
  configured: boolean;
  recipient: string | null;
  smtp_host: string | null;
  security: string | null;
  counts: Record<string, number>;
  notifications: NotificationItem[];
}

interface IntelligenceData {
  generated_at: string;
  window_hours: number;
  settings: {
    window_hours: number;
    severe_threshold: number;
    total_threshold: number;
    cooldown_minutes: number;
    updated_at: string | null;
    updated_by: string;
  };
  totals: {
    districts_monitored: number;
    reports_in_window: number;
    severe_reports: number;
    elevated_districts: number;
    watch_districts: number;
  };
  districts: DistrictIntelligence[];
  alerts: IntelligenceAlert[];
  open_alert_count: number;
  data_note: string;
}


interface NewsfirstArticle {
  title: string;
  url: string;
  language: string;
  source_url: string;
  excerpt: string;
  published_label?: string | null;
}

interface NewsfirstCheck {
  report_reference: string;
  district: string;
  location_name: string | null;
  severity: string;
  status: string;
  checked_at: string | null;
  articles: NewsfirstArticle[];
  notice?: string;
  source_errors?: { language: string; message: string }[];
  languages_checked?: string[];
}

interface NewsfirstData {
  source: string;
  checks: NewsfirstCheck[];
  last_checked: string | null;
  notice?: string;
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
  const [activeTab, setActiveTab] = useState<'reports' | 'audit' | 'analytics' | 'riskmap' | 'intelligence' | 'media'>('riskmap');
  const [intelligence, setIntelligence] = useState<IntelligenceData | null>(null);
  const [intelligenceLoading, setIntelligenceLoading] = useState(false);
  const [savingIntelligenceSettings, setSavingIntelligenceSettings] = useState(false);
  const [notificationData, setNotificationData] = useState<NotificationData | null>(null);
  const [notificationBusy, setNotificationBusy] = useState(false);

  const [newsfirstData, setNewsfirstData] = useState<NewsfirstData | null>(null);
  const [newsfirstLoading, setNewsfirstLoading] = useState(false);
  const [newsfirstError, setNewsfirstError] = useState('');

  const [digestPreferences, setDigestPreferences] = useState({ daily_digest_enabled: false, daily_digest_hour: 18 });

  const [intelligenceSettings, setIntelligenceSettings] = useState({ window_hours: 24, severe_threshold: 3, total_threshold: 8, cooldown_minutes: 180 });
  const riskMapElement = useRef<HTMLDivElement | null>(null);
  const riskMapInstance = useRef<L.Map | null>(null);
  const riskMapLayer = useRef<L.LayerGroup | null>(null);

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

      const raw = await response.text();
      let data: any = {};
      try { data = raw ? JSON.parse(raw) : {}; } catch { data = { detail: raw }; }

      if (!response.ok) {
        throw new Error(
          typeof data.detail === 'string'
            ? data.detail
            : `Request failed (HTTP ${response.status}).`
        );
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


  const loadIntelligence = useCallback(async () => {
    if (!token) return;
    setIntelligenceLoading(true);
    try {
      const data = await authorizedFetch('/api/admin/intelligence');
      setIntelligence(data as IntelligenceData);
      if (data?.settings) {
        setIntelligenceSettings({
          window_hours: data.settings.window_hours,
          severe_threshold: data.settings.severe_threshold,
          total_threshold: data.settings.total_threshold,
          cooldown_minutes: data.settings.cooldown_minutes,
        });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load flood intelligence.');
    } finally {
      setIntelligenceLoading(false);
    }
  }, [token, authorizedFetch]);


  const loadNewsfirstChecks = useCallback(async () => {
    if (!token) return;

    setNewsfirstLoading(true);
    setNewsfirstError('');

    try {
      const data = await authorizedFetch('/api/admin/newsfirst/checks?limit=100');
      setNewsfirstData(data as NewsfirstData);
    } catch (err) {
      setNewsfirstError(
        err instanceof Error
          ? err.message
          : 'Could not load Newsfirst checks.'
      );
    } finally {
      setNewsfirstLoading(false);
    }
  }, [token, authorizedFetch]);

  const loadNotifications = useCallback(async () => {
    if (!token) return;
    try {
      const data = await authorizedFetch('/api/admin/notifications');
      setNotificationData(data as NotificationData);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load notification history.');
    }
  }, [token, authorizedFetch]);

  const loadDigestPreferences = useCallback(async () => {
    if (!token) return;
    try {
      const data = await authorizedFetch('/api/admin/notifications/preferences');
      setDigestPreferences({ daily_digest_enabled: Boolean(data.daily_digest_enabled), daily_digest_hour: Number(data.daily_digest_hour ?? 18) });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load digest preferences.');
    }
  }, [token, authorizedFetch]);

  async function saveDigestPreferences() {
    setNotificationBusy(true);
    setError('');
    try {
      const result = await authorizedFetch('/api/admin/notifications/preferences', { method: 'PUT', body: JSON.stringify(digestPreferences) });
      setMessage(result.message || 'Daily digest preferences saved.');
      await loadDigestPreferences();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save digest preferences.');
    } finally {
      setNotificationBusy(false);
    }
  }

  async function sendTestEmail() {
    setNotificationBusy(true);
    setError('');
    setMessage('');
    try {
      const result = await authorizedFetch('/api/admin/notifications/test', { method: 'POST' });
      setMessage(result.message || 'Test email sent.');
      await loadNotifications();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Test email failed.');
    } finally {
      setNotificationBusy(false);
    }
  }

  async function retryEmailNotifications() {
    setNotificationBusy(true);
    setError('');
    try {
      const result = await authorizedFetch('/api/admin/notifications/retry', { method: 'POST' });
      setMessage(result.message || 'Notification retry completed.');
      await loadNotifications();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not retry notifications.');
    } finally {
      setNotificationBusy(false);
    }
  }

  async function saveIntelligenceSettings() {
    setSavingIntelligenceSettings(true);
    setError('');
    setMessage('');
    try {
      await authorizedFetch('/api/admin/intelligence/settings', {
        method: 'PUT',
        body: JSON.stringify(intelligenceSettings),
      });
      setMessage('Flood intelligence thresholds saved.');
      await loadIntelligence();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save alert thresholds.');
    } finally {
      setSavingIntelligenceSettings(false);
    }
  }

  async function acknowledgeIntelligenceAlert(alertId: number) {
    try {
      await authorizedFetch(`/api/admin/alerts/${alertId}/acknowledge`, { method: 'PATCH' });
      await loadIntelligence();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not acknowledge alert.');
    }
  }

  useEffect(() => {
    if (token) loadReports();
  }, [token, loadReports]);

  useEffect(() => {
    if (token && activeTab === 'audit') loadAudit();
    if (token && (activeTab === 'analytics' || activeTab === 'riskmap')) loadAnalytics();
    if (token && activeTab === 'intelligence') loadIntelligence();
    if (token && activeTab === 'media') loadNewsfirstChecks();
    if (token && activeTab === 'intelligence') { loadNotifications(); loadDigestPreferences(); }
  }, [token, activeTab, loadAudit, loadAnalytics, loadIntelligence, loadNewsfirstChecks, loadNotifications, loadDigestPreferences]);

  // Keep map/analytics data fresh while the administrator is viewing either tab.
  useEffect(() => {
    if (!token || (activeTab !== 'riskmap' && activeTab !== 'analytics')) return;
    const refresh = () => {
      if (document.visibilityState === 'visible') loadAnalytics();
    };
    const interval = window.setInterval(refresh, 30000);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      window.clearInterval(interval);
      document.removeEventListener('visibilitychange', refresh);
    };
  }, [token, activeTab, loadAnalytics]);

  useEffect(() => {
    if (!token || activeTab !== 'intelligence') return;
    const refresh = () => {
      if (document.visibilityState === 'visible') loadIntelligence();
    };
    const interval = window.setInterval(refresh, 60000);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      window.clearInterval(interval);
      document.removeEventListener('visibilitychange', refresh);
    };
  }, [token, activeTab, loadIntelligence]);

  useEffect(() => {
    if (!token || activeTab !== 'media') return;
    const refresh = () => {
      if (document.visibilityState === 'visible') loadNewsfirstChecks();
    };
    const interval = window.setInterval(refresh, 60000);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      window.clearInterval(interval);
      document.removeEventListener('visibilitychange', refresh);
    };
  }, [token, activeTab, loadNewsfirstChecks]);

  // Create the geographic risk map only while its tab is open.
  useEffect(() => {
    if (!token || activeTab !== 'riskmap' || !riskMapElement.current || riskMapInstance.current) return;

    const map = L.map(riskMapElement.current, { scrollWheelZoom: true }).setView([7.8, 80.7], 7);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap contributors',
      maxZoom: 18,
    }).addTo(map);
    const layer = L.layerGroup().addTo(map);
    riskMapInstance.current = map;
    riskMapLayer.current = layer;
    requestAnimationFrame(() => map.invalidateSize());

    return () => {
      map.remove();
      riskMapInstance.current = null;
      riskMapLayer.current = null;
    };
  }, [token, activeTab]);

  // Draw severity markers and numbered, expandable nearby-report clusters.
  useEffect(() => {
    if (activeTab !== 'riskmap' || !riskMapInstance.current || !riskMapLayer.current) return;
    const map = riskMapInstance.current;
    const layer = riskMapLayer.current;
    layer.clearLayers();

    const mapCutoff = analyticsPeriod === 'all'
      ? null
      : (() => {
          const date = new Date();
          date.setHours(0, 0, 0, 0);
          date.setDate(date.getDate() - (Number(analyticsPeriod) - 1));
          return date.getTime();
        })();

    const located = analyticsReports.filter((report) => {
      const timestamp = new Date(report.created_at).getTime();
      if (!Number.isFinite(timestamp)) return false;
      if (mapCutoff !== null && timestamp < mapCutoff) return false;
      return (
        typeof report.latitude === 'number' &&
        Number.isFinite(report.latitude) &&
        typeof report.longitude === 'number' &&
        Number.isFinite(report.longitude) &&
        report.latitude >= 5.8 &&
        report.latitude <= 10.1 &&
        report.longitude >= 79.4 &&
        report.longitude <= 82.1
      );
    });

    const escapePopup = (value: string) => value.replace(/[&<>"']/g, (char) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    }[char] || char));
    const colorFor = (severity: string) =>
      severity === 'Severe' ? '#d83b42' : severity === 'Moderate' ? '#e49a25' : '#1688c9';
    const cells = new Map<string, Report[]>();
    located.forEach((report) => {
      const key = `${Math.round(report.latitude! * 100)},${Math.round(report.longitude! * 100)}`;
      const group = cells.get(key) || [];
      group.push(report);
      cells.set(key, group);
    });

    const bounds: L.LatLngTuple[] = [];
    cells.forEach((group) => {
      const lat = group.reduce((sum, report) => sum + report.latitude!, 0) / group.length;
      const lng = group.reduce((sum, report) => sum + report.longitude!, 0) / group.length;
      bounds.push([lat, lng]);
      const severe = group.filter((report) => report.severity === 'Severe').length;
      const moderate = group.filter((report) => report.severity === 'Moderate').length;
      const low = group.filter((report) => report.severity === 'Low').length;
      const dominant = severe >= moderate && severe >= low ? 'Severe' : moderate >= low ? 'Moderate' : 'Low';

      if (group.length > 1) {
        const cluster = L.circle([lat, lng], {
          radius: 650,
          color: colorFor(dominant),
          weight: 2,
          fillColor: colorFor(dominant),
          fillOpacity: 0.13,
        });
        cluster.bindPopup(
          `<strong>Approximate nearby-report area</strong>` +
          `<br><b>${group.length} reports</b> grouped within an approximate 1 km coordinate cell` +
          `<br><span style="color:#d83b42">Severe: ${severe}</span> · ` +
          `<span style="color:#b7791f">Moderate: ${moderate}</span> · ` +
          `<span style="color:#1688c9">Low: ${low}</span>` +
          `<br><small>This circle is a visual grouping, not a flood boundary.</small>`
        );
        cluster.addTo(layer);

        const incidentRows = group
          .slice()
          .sort((a, b) => {
            const rank = (value: string) => value === 'Severe' ? 0 : value === 'Moderate' ? 1 : 2;
            return rank(a.severity) - rank(b.severity) ||
              new Date(b.created_at).getTime() - new Date(a.created_at).getTime();
          })
          .map((report) =>
            `<li style="margin:7px 0;padding-bottom:7px;border-bottom:1px solid #e5e7eb">` +
            `<b>${escapePopup(report.reference)}</b> · ` +
            `<span style="color:${colorFor(report.severity)}">${escapePopup(report.severity)}</span>` +
            `<br>${escapePopup(report.district)} · ${escapePopup(report.location_name || 'Location not specified')}` +
            `<br><small>${escapePopup(report.verification_status)} · ${escapePopup(new Date(report.created_at).toLocaleString())}</small>` +
            `<br>${escapePopup(report.description.slice(0, 180))}${report.description.length > 180 ? '…' : ''}` +
            `</li>`
          ).join('');

        const numbered = L.marker([lat, lng], {
          icon: L.divIcon({
            className: 'floodlens-cluster-icon',
            html: `<span style="background:${colorFor(dominant)}">${group.length}</span>`,
            iconSize: [38, 38],
            iconAnchor: [19, 19],
          }),
          zIndexOffset: 1000,
        });
        numbered.bindPopup(
          `<div style="min-width:230px;max-width:310px">` +
          `<strong>Incident cluster · ${group.length} reports</strong>` +
          `<p style="margin:6px 0">Severe: <b>${severe}</b> · Moderate: <b>${moderate}</b> · Low: <b>${low}</b></p>` +
          `<details><summary style="cursor:pointer;font-weight:600">Expand individual incidents</summary>` +
          `<ul style="padding-left:18px;max-height:240px;overflow:auto">${incidentRows}</ul></details>` +
          `<small>Reports are community submissions and may be unverified.</small></div>`,
          { maxWidth: 340 }
        );
        numbered.addTo(layer);
      }

      group.forEach((report) => {
        const marker = L.circleMarker([report.latitude!, report.longitude!], {
          radius: report.severity === 'Severe' ? 9 : report.severity === 'Moderate' ? 7 : 6,
          color: '#ffffff',
          weight: 2,
          fillColor: colorFor(report.severity),
          fillOpacity: 0.95,
        });
        marker.bindPopup(
          `<strong>${escapePopup(report.reference)}</strong>` +
          `<br>District: ${escapePopup(report.district)}` +
          `<br>Location: ${escapePopup(report.location_name || 'Not specified')}` +
          `<br>Reported severity: <b>${escapePopup(report.severity)}</b>` +
          `<br>Review: ${escapePopup(report.verification_status)}` +
          `<br>Date: ${escapePopup(new Date(report.created_at).toLocaleString())}` +
          `<br><small>${escapePopup(report.description.slice(0, 220))}</small>`
        );
        marker.addTo(layer);
      });
    });

    if (bounds.length > 1) map.fitBounds(bounds, { padding: [35, 35], maxZoom: 12 });
    else if (bounds.length === 1) map.setView(bounds[0], 12);
    else map.setView([7.8, 80.7], 7);
    requestAnimationFrame(() => map.invalidateSize());
  }, [activeTab, analyticsReports, analyticsPeriod]);

  async function reviewReport(
    reference: string,
    status: 'VERIFIED' | 'REJECTED' | 'UNVERIFIED'
  ) {
    const reviewNotes = notes[reference]?.trim() || '';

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

      setReports((current) => current.map((item) =>
        item.reference === reference
          ? {
              ...item,
              verification_status: status,
              review_notes: reviewNotes || null,
              reviewed_at: new Date().toISOString(),
            }
          : item
      ));
      setMessage(`${reference} successfully updated to ${status}.`);
      if (activeTab === 'audit') await loadAudit();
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
  const isValidSriLankaGps = (report: Report) =>
    typeof report.latitude === 'number' &&
    Number.isFinite(report.latitude) &&
    typeof report.longitude === 'number' &&
    Number.isFinite(report.longitude) &&
    report.latitude >= 5.8 &&
    report.latitude <= 10.1 &&
    report.longitude >= 79.4 &&
    report.longitude <= 82.1;

  const gpsReportsForPeriod = periodReports.filter(isValidSriLankaGps);
  const noGpsReportsForPeriod = periodReports.filter((report) => !isValidSriLankaGps(report));
  const locatedReports = gpsReportsForPeriod.length;

  const districtRiskAnalytics = Array.from(
    gpsReportsForPeriod.reduce((map, report) => {
      const district = report.district || 'Not specified';
      const current = map.get(district) || { total: 0, severe: 0, moderate: 0, low: 0 };
      current.total += 1;
      if (report.severity === 'Severe') current.severe += 1;
      else if (report.severity === 'Moderate') current.moderate += 1;
      else if (report.severity === 'Low') current.low += 1;
      map.set(district, current);
      return map;
    }, new Map<string, { total: number; severe: number; moderate: number; low: number }>())
  ).sort((a, b) => b[1].total - a[1].total);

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
            <strong>HYDROSENTRY</strong>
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

        <div className="admin-workspace"><aside className="admin-tabs admin-sidebar" aria-label="Administration sections">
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
          <button
            className={activeTab === 'riskmap' ? 'active' : ''}
            onClick={() => setActiveTab('riskmap')}
          >
            Geographic risk map
          </button>
          <button
            className={activeTab === 'intelligence' ? 'active' : ''}
            onClick={() => setActiveTab('intelligence')}
          >
            Early-warning engine
            {intelligence?.open_alert_count ? ` (${intelligence.open_alert_count})` : ''}
          </button>
          <button
            className={activeTab === 'media' ? 'active' : ''}
            onClick={() => setActiveTab('media')}
          >
            Media Monitoring
          </button>
        </aside>
        <div className="admin-tab-content">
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
                  <div className="hydro-ai-photo-panel">
                    {report.photo_url ? (
                      <img
                        className="hydro-ai-report-photo"
                        src={`${API_BASE_URL}${report.photo_url}`}
                        alt={`Photograph attached to report ${report.reference}`}
                        loading="lazy"
                      />
                    ) : (
                      <p className="hydro-ai-no-photo">No photograph attached to this report.</p>
                    )}

                    {Boolean(report.ai_analysis) && (() => {
                        const result: any = report.ai_analysis;
                        const workflow = Array.isArray(result?.workflow_result)
                          ? result.workflow_result[0]
                          : null;
                        const classification = workflow?.image_classification;
                        const predictions: any[] = Array.isArray(workflow?.detections?.predictions)
                          ? workflow.detections.predictions
                          : [];
                        const counts: Record<string, number> = {};

                        predictions.forEach((item: any) => {
                          const label = String(item?.class || 'other');
                          counts[label] = (counts[label] || 0) + 1;
                        });

                        return (
                          <div className="hydro-ai-result">
                            <h3>Roboflow Photo Assessment</h3>

                            <div className="hydro-ai-classification">
                              <span>Visual classification</span>
                              <strong>
                                {String(classification?.top || 'Classification unavailable').replace(/_/g, ' ')}
                              </strong>
                            </div>

                            <div className="hydro-ai-score-grid">
                              <div>
                                <span>Classification score</span>
                                <strong>
                                  {typeof classification?.confidence === 'number'
                                    ? `${(classification.confidence * 100).toFixed(1)}%`
                                    : 'Not provided'}
                                </strong>
                              </div>
                              <div>
                                <span>Detected features</span>
                                <strong>{predictions.length}</strong>
                              </div>
                            </div>

                            <h4>Detected visual features</h4>

                            {Object.keys(counts).length > 0 ? (
                              <div className="hydro-ai-detections">
                                {Object.entries(counts).map(([label, count]) => (
                                  <div className="hydro-ai-detection-item" key={label}>
                                    <span>{label.replace(/_/g, ' ')}</span>
                                    <strong>{count}</strong>
                                  </div>
                                ))}
                              </div>
                            ) : (
                              <p>No detection details returned.</p>
                            )}

                            <div className="hydro-ai-warning">
                              <strong>Administrator review required</strong>
                              <p>
                                AI findings describe visible photograph content only.
                                They do not establish incident probability, location,
                                date, water depth, damage or road safety.
                                Do not automatically verify or reject this report.
                              </p>
                            </div>

                            <details className="hydro-ai-technical">
                              <summary>View technical Roboflow output</summary>
                              <pre>{JSON.stringify(result, null, 2)}</pre>
                            </details>
                          </div>
                        );
                      })()}
                  </div>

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

        {activeTab === 'riskmap' && (
          <section className="risk-map-panel">
            <div className="risk-map-heading">
              <div>
                <h2>Live geographic monitoring</h2>
                <p>Map of community reports with valid GPS coordinates for the selected reporting period.</p>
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
                  {analyticsLoading ? 'Refreshing...' : '↻ Refresh map data'}
                </button>
              </div>
            </div>
            <div className="risk-map-kpis">
              <article><span>Reports in period</span><strong>{periodReports.length}</strong></article>
              <article><span>GPS located reports</span><strong>{locatedReports}</strong></article>
              <article><span>Without valid GPS</span><strong>{noGpsReportsForPeriod.length}</strong></article>
              <article><span>Severe GPS reports</span><strong className="analytics-severe">{gpsReportsForPeriod.filter((report) => report.severity === 'Severe').length}</strong></article>
              <article><span>Districts represented</span><strong>{districtRiskAnalytics.length}</strong></article>
            </div>
            <style>{`
              .floodlens-cluster-icon { background: transparent; border: 0; }
              .floodlens-cluster-icon span { display:flex;align-items:center;justify-content:center;width:38px;height:38px;border:3px solid #fff;border-radius:50%;box-shadow:0 2px 9px #0005;color:#fff;font-weight:800;font-size:13px; }
              .risk-map-extra-grid { display:grid;grid-template-columns:minmax(0,1.25fr) minmax(280px,1fr);gap:16px;margin-top:18px; }
              .risk-map-extra-card { min-width:0;background:#fff;border:1px solid #e5e7eb;border-radius:14px;padding:16px; }
              .risk-map-extra-card h3 { margin:0 0 12px;font-size:1rem; }
              .risk-map-table-wrap { overflow-x:auto; }
              .risk-map-table { width:100%;border-collapse:collapse;font-size:.88rem; }
              .risk-map-table th,.risk-map-table td { padding:9px 8px;text-align:left;border-bottom:1px solid #edf0f3;white-space:nowrap; }
              .risk-map-table th { color:#64748b;font-weight:650; }
              .risk-map-no-gps { display:grid;gap:9px;max-height:360px;overflow:auto; }
              .risk-map-no-gps article { border:1px solid #edf0f3;border-radius:10px;padding:10px; }
              .risk-map-no-gps strong { display:block; }
              .risk-map-no-gps p { margin:4px 0;color:#64748b;font-size:.85rem; }
              .risk-map-refresh-note { color:#64748b;font-size:.78rem;margin:8px 0 0; }
              @media(max-width:760px) { .risk-map-extra-grid { grid-template-columns:1fr; } }
            `}</style>
            <div className="risk-map-legend">
              <span><i className="risk-dot risk-severe" /> Severe report</span>
              <span><i className="risk-dot risk-moderate" /> Moderate report</span>
              <span><i className="risk-dot risk-low" /> Low report</span>
              <span><i className="risk-ring" /> Approx. 1 km nearby-report grouping</span>
              <span><b>Numbered circles</b> indicate multiple reports in a cluster; select to expand incidents.</span>
            </div>
            <div ref={riskMapElement} className="risk-map-canvas" aria-label="Map of community flood reports in Sri Lanka" />
            {locatedReports === 0 && <p className="risk-map-empty">No reports with valid Sri Lankan GPS coordinates are available for this period. See the no-GPS report list below.</p>}
            <p className="risk-map-refresh-note">Map data refreshes automatically every 30 seconds while this dashboard is visible.</p>
            <div className="risk-map-extra-grid">
              <section className="risk-map-extra-card">
                <h3>GPS report concentration by district</h3>
                {districtRiskAnalytics.length === 0 ? <p className="analytics-empty">No GPS-based district counts for this period.</p> : (
                  <div className="risk-map-table-wrap">
                    <table className="risk-map-table">
                      <thead><tr><th>District</th><th>Total</th><th>Severe</th><th>Moderate</th><th>Low</th></tr></thead>
                      <tbody>
                        {districtRiskAnalytics.map(([district, counts]) => (
                          <tr key={district}>
                            <td>{district}</td><td><strong>{counts.total}</strong></td>
                            <td>{counts.severe}</td><td>{counts.moderate}</td><td>{counts.low}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>
              <section className="risk-map-extra-card">
                <h3>Reports without valid GPS ({noGpsReportsForPeriod.length})</h3>
                <p className="analytics-empty">These reports remain included in report and district analytics but cannot be placed accurately on the map.</p>
                {noGpsReportsForPeriod.length === 0 ? <p className="analytics-empty">All reports in this period have valid Sri Lankan GPS coordinates.</p> : (
                  <div className="risk-map-no-gps">
                    {noGpsReportsForPeriod.map((report) => (
                      <article key={report.reference}>
                        <strong>{report.reference} · {report.severity}</strong>
                        <p>{report.district} District · {report.location_name || 'Location not specified'}</p>
                        <p>{report.verification_status} · {new Date(report.created_at).toLocaleString()}</p>
                        <p>{report.description.slice(0, 160)}{report.description.length > 160 ? '…' : ''}</p>
                      </article>
                    ))}
                  </div>
                )}
              </section>
            </div>
            <div className="risk-map-disclaimer">
              <strong>Interpretation and limitations:</strong> Markers represent submitted reports, not confirmed flood extents. Numbered clusters group reports by approximate 1 km coordinate cells. Cluster circles are visual groupings, not hydrological risk zones. Report severity is community-submitted and may be unverified. This map is not an official warning or a predictive flood model. Map tiles require an internet connection.
            </div>
          </section>
        )}

        {activeTab === 'intelligence' && (
          <section className="analytics-panel">
            <div className="analytics-toolbar">
              <div>
                <h2>Flood intelligence and early-warning engine</h2>
                <p>Detect unusual concentrations of community-submitted reports by district.</p>
              </div>
              <button className="admin-primary" onClick={loadIntelligence} disabled={intelligenceLoading}>
                {intelligenceLoading ? 'Checking...' : '↻ Evaluate now'}
              </button>
            </div>

            <div className="admin-warning">
              <strong>Community-report indicators only</strong>
              <p>This engine identifies report volume and severity patterns. It does not measure river levels, rainfall, inundation, or predict flooding. It is not an official government warning. Rejected reports are excluded; unverified and verified submissions are included and labelled.</p>
            </div>

            <div className="risk-map-kpis">
              <article><span>Reports in monitoring window</span><strong>{intelligence?.totals.reports_in_window ?? '—'}</strong></article>
              <article><span>Severe submissions</span><strong className="analytics-severe">{intelligence?.totals.severe_reports ?? '—'}</strong></article>
              <article><span>Elevated / critical districts</span><strong>{intelligence?.totals.elevated_districts ?? '—'}</strong></article>
              <article><span>Open administrator alerts</span><strong>{intelligence?.open_alert_count ?? '—'}</strong></article>
            </div>

            <div className="risk-map-extra-grid intelligence-layout">
              <section className="risk-map-extra-card">
                <h3>Alert threshold configuration</h3>
                <p className="analytics-empty">Thresholds are stored in the backend database and apply to all administrators.</p>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(180px,1fr))', gap: 12 }}>
                  <label>Monitoring window (hours)
                    <input type="number" min={1} max={168} value={intelligenceSettings.window_hours} onChange={(event) => setIntelligenceSettings((current) => ({ ...current, window_hours: Number(event.target.value) }))} />
                  </label>
                  <label>Severe reports to trigger critical alert
                    <input type="number" min={1} max={100} value={intelligenceSettings.severe_threshold} onChange={(event) => setIntelligenceSettings((current) => ({ ...current, severe_threshold: Number(event.target.value) }))} />
                  </label>
                  <label>Total reports to trigger activity alert
                    <input type="number" min={2} max={500} value={intelligenceSettings.total_threshold} onChange={(event) => setIntelligenceSettings((current) => ({ ...current, total_threshold: Number(event.target.value) }))} />
                  </label>
                  <label>Repeat-alert cooldown (minutes)
                    <input type="number" min={5} max={1440} value={intelligenceSettings.cooldown_minutes} onChange={(event) => setIntelligenceSettings((current) => ({ ...current, cooldown_minutes: Number(event.target.value) }))} />
                  </label>
                </div>
                <button className="admin-primary" style={{ marginTop: 14 }} onClick={saveIntelligenceSettings} disabled={savingIntelligenceSettings}>
                  {savingIntelligenceSettings ? 'Saving...' : 'Save thresholds'}
                </button>
                {intelligence?.settings.updated_at && <p className="risk-map-refresh-note">Last changed by {intelligence.settings.updated_by} · {new Date(intelligence.settings.updated_at).toLocaleString()}</p>}
              </section>

              <section className="risk-map-extra-card">
                <div className="analytics-card-heading">
                  <h3>Email notification delivery</h3>
                  <span>{notificationData?.configured ? 'CONFIGURED' : 'NOT CONFIGURED'}</span>
                </div>
                <p className="analytics-empty">
                  {notificationData?.configured
                    ? `SMTP: ${notificationData.smtp_host} · Recipient: ${notificationData.recipient}`
                    : 'Configure SMTP settings in the backend PowerShell session, then restart Uvicorn. Credentials remain on the server.'}
                </p>
                <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginTop: 12 }}>
                  <button className="admin-primary" onClick={sendTestEmail} disabled={notificationBusy || !notificationData?.configured}>
                    {notificationBusy ? 'Please wait...' : 'Send test email'}
                  </button>
                  <button className="analytics-export" onClick={retryEmailNotifications} disabled={notificationBusy}>
                    Retry pending / failed notifications
                  </button>
                  <button className="analytics-export" onClick={loadNotifications} disabled={notificationBusy}>
                    Refresh history
                  </button>
                </div>
                <div className="risk-map-kpis" style={{ marginTop: 14 }}>
                  <article><span>Sent / submitted</span><strong>{(notificationData?.counts.SENT ?? 0)}</strong></article>
                  <article><span>Pending</span><strong>{notificationData?.counts.PENDING ?? 0}</strong></article>
                  <article><span>Failed</span><strong>{notificationData?.counts.FAILED ?? 0}</strong></article>
                </div>
                <p className="risk-map-refresh-note">CRITICAL email notifications are high priority. Retries use increasing delays and stop after five attempts.</p>
                <h4 style={{ marginTop: 16 }}>Recent email notifications</h4>
                {!notificationData || notificationData.notifications.length === 0 ? (
                  <p className="analytics-empty">No notifications recorded yet.</p>
                ) : (
                  <div className="risk-map-table-wrap notification-table-wrap">
                    <table className="risk-map-table">
                      <thead><tr><th>Type</th><th>Subject</th><th>Recipient</th><th>Priority</th><th>Status</th><th>Attempts</th><th>Next retry</th><th>Time</th></tr></thead>
                      <tbody>{notificationData.notifications.map((item) => (
                        <tr key={item.id}>
                          <td>{item.notification_type}</td><td>{item.subject}</td><td>{item.recipient}</td>
                          <td>{item.priority === 'HIGH' ? 'HIGH' : 'NORMAL'}</td>
                          <td><span className={`intelligence-level ${item.status === 'SENT' || item.status === 'SUBMITTED' ? 'normal' : item.status === 'FAILED' ? 'critical' : 'open'}`}>{item.status}</span></td>
                          <td>{item.attempts}/5</td>
                          <td>{item.next_attempt_at ? new Date(item.next_attempt_at).toLocaleString() : '—'}</td>
                          <td>{new Date(item.sent_at || item.last_attempt_at || item.created_at).toLocaleString()}</td>
                        </tr>
                      ))}</tbody>
                    </table>
                    {notificationData.notifications.some((item) => item.last_error) && (
                      <p className="analytics-empty">Latest delivery error: {notificationData.notifications.find((item) => item.last_error)?.last_error}</p>
                    )}
                  </div>
                )}
              </section>

              <section className="risk-map-extra-card">
                <h3>District monitoring levels</h3>
                {!intelligence || intelligence.districts.length === 0 ? <p className="analytics-empty">No recent report activity in the selected monitoring window.</p> : (
                  <div className="risk-map-table-wrap">
                    <table className="risk-map-table">
                      <thead><tr><th>District</th><th>Level</th><th>Reports</th><th>Severe</th><th>Previous window</th><th>Change</th></tr></thead>
                      <tbody>{intelligence.districts.map((district) => (
                        <tr key={district.district}>
                          <td><strong>{district.district}</strong></td>
                          <td><span className={`intelligence-level ${district.level.toLowerCase()}`}>{district.level}</span></td>
                          <td>{district.total}</td><td>{district.severe}</td><td>{district.previous_total}</td>
                          <td>{district.change > 0 ? `+${district.change}` : district.change}</td>
                        </tr>
                      ))}</tbody>
                    </table>
                  </div>
                )}
              </section>
            </div>


            <section className="risk-map-extra-card" style={{ marginTop: 16 }}>
              <section className="risk-map-extra-card">
                <div className="analytics-card-heading"><h3>Daily email digest</h3><span>{digestPreferences.daily_digest_enabled ? 'ENABLED' : 'DISABLED'}</span></div>
                <p className="analytics-empty">Send one daily summary of non-rejected community reports, grouped by district and severity. Schedule uses Sri Lanka time (Asia/Colombo).</p>
                <label style={{ display: 'flex', alignItems: 'center', gap: 9, marginTop: 12 }}>
                  <input type="checkbox" checked={digestPreferences.daily_digest_enabled} onChange={(event) => setDigestPreferences((current) => ({ ...current, daily_digest_enabled: event.target.checked }))} />
                  Enable daily digest email
                </label>
                <label style={{ display: 'block', maxWidth: 260, marginTop: 12 }}>Daily send time (Sri Lanka time)
                  <input type="number" min={0} max={23} value={digestPreferences.daily_digest_hour} onChange={(event) => setDigestPreferences((current) => ({ ...current, daily_digest_hour: Math.max(0, Math.min(23, Number(event.target.value))) }))} />
                </label>
                <button className="admin-primary" style={{ marginTop: 12 }} onClick={saveDigestPreferences} disabled={notificationBusy}>Save digest settings</button>
                <p className="risk-map-refresh-note">The digest is queued once per Sri Lanka calendar day after the selected hour. Delivery uses the existing email retry system.</p>
              </section>
              <div className="analytics-card-heading"><h3>Administrator alert centre</h3><span>{intelligence?.alerts.length ?? 0} recent alerts</span></div>
              {!intelligence || intelligence.alerts.length === 0 ? <p className="analytics-empty">No threshold-based alerts have been generated. The backend checks reports automatically every 60 seconds while the server is running.</p> : (
                <div style={{ display: 'grid', gap: 10 }}>
                  {intelligence.alerts.map((alert) => (
                    <article key={alert.id} style={{ border: '1px solid #e2e8f0', borderLeft: `5px solid ${alert.level === 'CRITICAL' ? '#dc2626' : alert.level === 'ELEVATED' ? '#d97706' : '#0ea5e9'}`, borderRadius: 10, padding: 13, background: '#fff' }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
                        <div><strong>{alert.title}</strong><p style={{ margin: '5px 0', color: '#475569' }}>{alert.message}</p><small style={{ color: '#64748b' }}>{alert.district} District · {new Date(alert.created_at).toLocaleString()} · {alert.report_count} reports / {alert.severe_count} severe</small></div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                          <span className={`intelligence-level ${alert.level.toLowerCase()}`}>{alert.level}</span>
                          <span className={`intelligence-level ${alert.status === 'OPEN' ? 'open' : 'acknowledged'}`}>{alert.status}</span>
                          {alert.status === 'OPEN' && <button className="analytics-export" onClick={() => acknowledgeIntelligenceAlert(alert.id)}>Acknowledge</button>}
                        </div>
                      </div>
                      {alert.acknowledged_by && <small style={{ color: '#64748b' }}>Acknowledged by {alert.acknowledged_by} · {alert.acknowledged_at ? new Date(alert.acknowledged_at).toLocaleString() : ''}</small>}
                    </article>
                  ))}
                </div>
              )}
            </section>
            <p className="risk-map-refresh-note">Last evaluated: {intelligence?.generated_at ? new Date(intelligence.generated_at).toLocaleString() : 'Not yet evaluated'}. The backend evaluates reports and processes email notifications every 60 seconds while the server is running.</p>
            <div className="risk-map-disclaimer"><strong>How to interpret levels:</strong> CRITICAL means the severe-report threshold was reached; ELEVATED means the total-report threshold was reached; WATCH means activity is above the baseline watch trigger; NORMAL means neither threshold was reached. These are operational triage labels derived from community reports, not predictions of flood probability.</div>
          </section>
        )}

        {activeTab === 'media' && (
          <section className="analytics-panel">
            <div className="analytics-toolbar">
              <div>
                <h2>Media Monitoring</h2>
                <p>Newsfirst flood-related coverage checks across English, Sinhala and Tamil.</p>
              </div>
              <button
                className="admin-primary"
                onClick={loadNewsfirstChecks}
                disabled={newsfirstLoading}
              >
                {newsfirstLoading ? 'Refreshing...' : '↻ Refresh results'}
              </button>
            </div>

            <section className="risk-map-extra-card" style={{ marginTop: 16 }}>
              <div className="analytics-toolbar">
                <div>
                  <h3>Newsfirst Flood-News Corroboration</h3>
                  <p>Automatic checks across English, Sinhala and Tamil Newsfirst coverage.</p>
                </div>
                <button
                  className="analytics-export"
                  onClick={loadNewsfirstChecks}
                  disabled={newsfirstLoading}
                >
                  {newsfirstLoading ? 'Refreshing...' : 'Refresh results'}
                </button>
              </div>

              <div className="admin-warning">
                <strong>Media corroboration - not official verification</strong>
                <p>
                  HYDROSENTRY checks Newsfirst headlines for flood-related terms
                  and matching locations. A matching article does not prove that
                  an individual citizen report is genuine. No match does not mean
                  that flooding is absent. Source availability and language coverage
                  may vary.
                </p>
              </div>

              {newsfirstError && (
                <div className="admin-warning" role="alert">
                  <strong>Newsfirst check history could not be loaded</strong>
                  <p>{newsfirstError}</p>
                </div>
              )}

              {newsfirstLoading && !newsfirstData ? (
                <p className="analytics-empty">Loading Newsfirst check results...</p>
              ) : !newsfirstData || newsfirstData.checks.length === 0 ? (
                <p className="analytics-empty">
                  No Newsfirst checks have been recorded yet. New citizen reports
                  are checked automatically in the background.
                </p>
              ) : (
                <div style={{ display: 'grid', gap: 12, marginTop: 14 }}>
                  <div className="analytics-card-heading">
                    <strong>{newsfirstData.checks.length} recent report checks</strong>
                    <span>{newsfirstData.source}</span>
                  </div>

                  {newsfirstData.checks.map((check) => (
                    <article
                      key={check.report_reference}
                      style={{
                        border: '1px solid #e2e8f0',
                        borderLeft: `5px solid ${
                          check.status === 'MATCH_FOUND' ? '#0f9f6e' :
                          check.status === 'CHECK_FAILED' ? '#dc2626' : '#64748b'
                        }`,
                        borderRadius: 10,
                        padding: 13,
                        background: '#fff',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
                        <div>
                          <strong>{check.report_reference}</strong>
                          <p style={{ margin: '5px 0', color: '#64748b', fontSize: 13 }}>
                            {check.district} District · {check.location_name || 'Location not specified'} · {check.severity}
                          </p>
                          <small style={{ color: '#64748b' }}>
                            Checked: {check.checked_at ? new Date(check.checked_at).toLocaleString() : 'Pending'}
                            {check.languages_checked?.length ? ` · Languages: ${check.languages_checked.join(', ')}` : ''}
                          </small>
                        </div>
                        <span className={`intelligence-level ${
                          check.status === 'MATCH_FOUND' ? 'normal' :
                          check.status === 'CHECK_FAILED' ? 'critical' : 'open'
                        }`}>{check.status.replace(/_/g, ' ')}</span>
                      </div>

                      {check.articles.length > 0 ? (
                        <div style={{ display: 'grid', gap: 8, marginTop: 12 }}>
                          {check.articles.map((article) => (
                            <div key={article.url} style={{ borderTop: '1px solid #e2e8f0', paddingTop: 9 }}>
                              <strong style={{ display: 'block', color: '#0f172a' }}>{article.title}</strong>
                              <small style={{ color: '#64748b' }}>
                                Newsfirst · {article.language}
                                {article.published_label ? ` · Published: ${article.published_label}` : ''}
                              </small>
                              <div>
                                <a className="analytics-export" href={article.url} target="_blank" rel="noopener noreferrer">
                                  Open Newsfirst article
                                </a>
                              </div>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <p className="analytics-empty" style={{ marginTop: 9 }}>
                          {check.status === 'CHECK_FAILED'
                            ? 'Newsfirst could not be reached during this check.'
                            : 'No matching Newsfirst headline was found in the pages checked.'}
                        </p>
                      )}
                    </article>
                  ))}
                </div>
              )}

              <p className="risk-map-refresh-note">
                Sources: <a href="https://english.newsfirst.lk/" target="_blank" rel="noopener noreferrer">English</a>
                {' · '}<a href="https://sinhala.newsfirst.lk/" target="_blank" rel="noopener noreferrer">Sinhala</a>
                {' · '}<a href="https://www.newsfirst.lk/tamil/home" target="_blank" rel="noopener noreferrer">Tamil</a>
                {newsfirstData?.last_checked ? ` · Latest check: ${new Date(newsfirstData.last_checked).toLocaleString()}` : ''}
              </p>
            </section>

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

        </div>
        </div>

        <style>{`
          .intelligence-level { display:inline-flex;align-items:center;padding:4px 8px;border-radius:999px;font-size:.72rem;font-weight:800;letter-spacing:.02em;white-space:nowrap;background:#e2e8f0;color:#334155; }
          .intelligence-level.critical { background:#fee2e2;color:#991b1b; }
          .intelligence-level.elevated { background:#ffedd5;color:#9a3412; }
          .intelligence-level.watch { background:#e0f2fe;color:#075985; }
          .intelligence-level.normal { background:#dcfce7;color:#166534; }
          .intelligence-level.open { background:#fef3c7;color:#92400e; }
          .intelligence-level.acknowledged { background:#e2e8f0;color:#475569; }
          .risk-map-extra-card label { display:grid;gap:6px;font-size:.85rem;font-weight:650;color:#334155; }
          .risk-map-extra-card input { width:100%;min-width:0;padding:10px;border:1px solid #cbd5e1;border-radius:8px;font:inherit; }
        `}</style>
        <footer className="admin-footer">
          HYDROSENTRY · Administrator workspace · Community reports are not official warnings.
        </footer>
      </section>
    </main>
  );
}

export default Admin;
