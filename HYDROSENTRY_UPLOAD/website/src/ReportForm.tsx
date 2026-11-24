import { useEffect, useRef, useState } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { API_BASE_URL } from './lib/api';
import { saveQueuedReport } from './lib/offline-queue';

type ReporterType = 'Guest' | 'Registered';
type Severity = 'Low' | 'Moderate' | 'Severe';
type LocationMethod = 'gps' | 'map' | 'manual';

interface ReportFormProps {
  onClose: () => void;
  onSubmitted: () => void;
}

function createClientId(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) {
    return crypto.randomUUID();
  }
  return `web-${Date.now()}-${Math.random().toString(36).slice(2, 14)}`;
}

function ReportForm({ onClose, onSubmitted }: ReportFormProps) {
  const [reporterType, setReporterType] = useState<ReporterType>('Guest');
  const [reporterName, setReporterName] = useState('');
  const [phone, setPhone] = useState('');
  const [district, setDistrict] = useState('Batticaloa');
  const [locationName, setLocationName] = useState('');
  const [locationMethod, setLocationMethod] = useState<LocationMethod>('manual');
  const [latitude, setLatitude] = useState('');
  const [longitude, setLongitude] = useState('');
  const [severity, setSeverity] = useState<Severity>('Moderate');
  const [description, setDescription] = useState('');
  const [photo, setPhoto] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [successReference, setSuccessReference] = useState('');
  const [savedOffline, setSavedOffline] = useState(false);
  const mapElement = useRef<HTMLDivElement | null>(null);
  const mapInstance = useRef<L.Map | null>(null);
  const markerInstance = useRef<L.CircleMarker | null>(null);
  const [photoPreview, setPhotoPreview] = useState('');

  // Initialize the report-location picker once. The circle marker avoids
  // Leaflet's default image-path issues in Vite production builds.
  useEffect(() => {
    if (!mapElement.current || mapInstance.current) return;

    const initialLat = Number(latitude);
    const initialLng = Number(longitude);
    const hasInitialPoint = latitude.trim() !== '' && longitude.trim() !== '' &&
      Number.isFinite(initialLat) && Number.isFinite(initialLng);
    const map = L.map(mapElement.current).setView(
      hasInitialPoint ? [initialLat, initialLng] : [7.73, 81.69],
      hasInitialPoint ? 14 : 9
    );

    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap contributors',
    }).addTo(map);

    mapInstance.current = map;

    if (hasInitialPoint) {
      markerInstance.current = L.circleMarker([initialLat, initialLng], {
        radius: 9, color: '#ffffff', weight: 3, fillColor: '#e54848', fillOpacity: 1,
      }).addTo(map);
    }

    map.on('click', (event: L.LeafletMouseEvent) => {
      const { lat, lng } = event.latlng;
      if (markerInstance.current) markerInstance.current.setLatLng([lat, lng]);
      else {
        markerInstance.current = L.circleMarker([lat, lng], {
          radius: 9, color: '#ffffff', weight: 3, fillColor: '#e54848', fillOpacity: 1,
        }).addTo(map);
      }
      setLatitude(lat.toFixed(6));
      setLongitude(lng.toFixed(6));
      setLocationMethod('map');
      setError('');
    });

    requestAnimationFrame(() => map.invalidateSize());
    const resizeObserver = new ResizeObserver(() => map.invalidateSize());
    if (mapElement.current) resizeObserver.observe(mapElement.current);

    return () => {
      resizeObserver.disconnect();
      map.remove();
      mapInstance.current = null;
      markerInstance.current = null;
    };
    // Map lifecycle is intentionally tied to the modal mount only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Keep the marker synchronized with GPS and manual coordinate entry.
  useEffect(() => {
    const map = mapInstance.current;
    if (!map) return;
    const lat = Number(latitude);
    const lng = Number(longitude);
    const valid = latitude.trim() !== '' && longitude.trim() !== '' &&
      Number.isFinite(lat) && Number.isFinite(lng) && lat >= -90 && lat <= 90 && lng >= -180 && lng <= 180;
    if (!valid) {
      if (markerInstance.current) { map.removeLayer(markerInstance.current); markerInstance.current = null; }
      return;
    }
    if (markerInstance.current) markerInstance.current.setLatLng([lat, lng]);
    else markerInstance.current = L.circleMarker([lat, lng], {
      radius: 9, color: '#ffffff', weight: 3, fillColor: '#e54848', fillOpacity: 1,
    }).addTo(map);
    map.panTo([lat, lng]);
  }, [latitude, longitude]);

  useEffect(() => {
    if (!photo) { setPhotoPreview(''); return; }
    const url = URL.createObjectURL(photo);
    setPhotoPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [photo]);

  async function useCurrentLocation() {
    setError('');
    if (!navigator.geolocation) {
      setError('This browser does not support GPS location.');
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (position) => {
        setLatitude(position.coords.latitude.toFixed(6));
        setLongitude(position.coords.longitude.toFixed(6));
        setLocationMethod('gps');
      },
      (geoError) => {
        setError(
          geoError.code === geoError.PERMISSION_DENIED
            ? 'Location permission was denied. Enter the coordinates manually instead.'
            : 'Could not obtain your location. Please try again or enter coordinates manually.'
        );
      },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 30000 }
    );
  }

  function handlePhotoChange(file: File | undefined) {
    setError('');
    if (!file) {
      setPhoto(null);
      return;
    }
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
      setError('Choose a JPEG, PNG or WebP image.');
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setError('The photograph must be 5 MB or smaller.');
      return;
    }
    setPhoto(file);
  }

  async function submitReport(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError('');

    const lat = latitude.trim() === '' ? null : Number(latitude);
    const lon = longitude.trim() === '' ? null : Number(longitude);

    if ((lat === null) !== (lon === null)) {
      setError('Enter both latitude and longitude, or leave both empty.');
      return;
    }
    if (lat !== null && (!Number.isFinite(lat) || lat < -90 || lat > 90)) {
      setError('Latitude must be between -90 and 90.');
      return;
    }
    if (lon !== null && (!Number.isFinite(lon) || lon < -180 || lon > 180)) {
      setError('Longitude must be between -180 and 180.');
      return;
    }
    if (reporterType === 'Registered' && !phone.trim()) {
      setError('Registered reporters must provide a phone number.');
      return;
    }

    const payload = {
      reporter_type: reporterType,
      reporter_name: reporterName.trim() || null,
      phone: phone.trim() || null,
      district: district.trim(),
      location_name: locationName.trim() || null,
      latitude: lat,
      longitude: lon,
      location_method: locationMethod,
      severity,
      description: description.trim(),
      client_id: createClientId(),
    };

    setBusy(true);
    try {
      // If the browser already knows it is offline, persist immediately.
      if (!navigator.onLine) {
        await saveQueuedReport(payload, photo);
        setSavedOffline(true);
        setSuccessReference(`LOCAL-${payload.client_id.slice(0, 8).toUpperCase()}`);
        return;
      }

      let response: Response;
      try {
        if (photo) {
          const body = new FormData();
          body.append('report_data', JSON.stringify(payload));
          body.append('photo', photo, photo.name);
          response = await fetch(`${API_BASE_URL}/api/reports/with-photo`, {
            method: 'POST',
            body,
          });
        } else {
          response = await fetch(`${API_BASE_URL}/api/reports`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
          });
        }
      } catch {
        // Network failure: keep the exact client_id so server retries are idempotent.
        await saveQueuedReport(payload, photo);
        setSavedOffline(true);
        setSuccessReference(`LOCAL-${payload.client_id.slice(0, 8).toUpperCase()}`);
        return;
      }

      const result = await response.json().catch(() => ({}));
      if (!response.ok) {
        const detail = result && typeof result === 'object' ? result.detail : undefined;
        throw new Error(
          typeof detail === 'string'
            ? detail
            : Array.isArray(detail)
              ? detail.map((item: { msg?: string }) => item.msg || 'Invalid field').join(' ')
              : `The server could not accept the report (HTTP ${response.status}).`
        );
      }
      setSavedOffline(false);
      setSuccessReference(result.reference || 'Submitted');
    } catch (submitError) {
      setError(
        submitError instanceof Error
          ? submitError.message
          : 'Unable to save the report. Check browser storage permissions and try again.'
      );
    } finally {
      setBusy(false);
    }
  }

  if (successReference) {
    return (
      <div className="report-modal-backdrop" role="presentation">
        <section className="report-modal report-success" role="dialog" aria-modal="true" aria-labelledby="report-success-title">
          <button className="report-modal-close" onClick={onClose} aria-label="Close">×</button>
          <div className="report-success-icon">✓</div>
          <p className="report-form-eyebrow">HYDROSENTRY</p>
          <h2 id="report-success-title">{savedOffline ? 'Report saved on this device' : 'Report submitted'}</h2>
          <p>{savedOffline ? 'Your report and photograph are safely queued in this browser. They will be uploaded when a connection is available.' : 'Your community report was received by the server.'}</p>
          <div className="submitted-reference">{successReference}</div>
          <p className="report-disclaimer">{savedOffline ? 'This is a local queue reference, not the server report reference. Check Offline reports for synchronisation status.' : 'The report is UNVERIFIED until reviewed by an authorized administrator. It is not an official government warning.'}</p>
          <button className="report-submit-button" onClick={onSubmitted}>Return to flood map</button>
        </section>
      </div>
    );
  }

  return (
    <div className="report-modal-backdrop" role="presentation" onMouseDown={(event) => {
      if (event.target === event.currentTarget && !busy) onClose();
    }}>
      <section className="report-modal" role="dialog" aria-modal="true" aria-labelledby="report-form-title">
        <button className="report-modal-close" onClick={onClose} aria-label="Close" disabled={busy}>×</button>
        <p className="report-form-eyebrow">COMMUNITY FLOOD REPORT</p>
        <h2 id="report-form-title">Report a flood</h2>
        <p className="report-form-intro">Share accurate local information to help your community stay informed.</p>

        {error && <div className="report-form-error" role="alert">{error}</div>}

        <form onSubmit={submitReport}>
          <div className="report-form-grid">
            <label>
              Reporter type
              <select value={reporterType} onChange={(e) => setReporterType(e.target.value as ReporterType)}>
                <option value="Guest">Guest</option>
                <option value="Registered">Registered</option>
              </select>
            </label>
            <label>
              Reporter name (optional)
              <input value={reporterName} onChange={(e) => setReporterName(e.target.value)} maxLength={100} />
            </label>
            <label>
              Phone {reporterType === 'Registered' ? '(required)' : '(optional)'}
              <input value={phone} onChange={(e) => setPhone(e.target.value)} maxLength={30} type="tel" required={reporterType === 'Registered'} />
            </label>
            <label>
              District
              <select value={district} onChange={(e) => setDistrict(e.target.value)} required>
                <option>Batticaloa</option>
                <option>Ampara</option>
                <option>Trincomalee</option>
                <option>Other</option>
              </select>
            </label>
            <label className="report-form-wide">
              Location / village / landmark
              <input value={locationName} onChange={(e) => setLocationName(e.target.value)} maxLength={200} placeholder="e.g. Kattankudy, near the main bridge" />
            </label>
          </div>

          <div className="report-location-panel">
            <div className="report-location-heading">
              <strong>Location coordinates</strong>
              <button type="button" className="gps-button" onClick={useCurrentLocation} disabled={busy}>◎ Use my GPS</button>
            </div>
            <div className="report-map-instructions">Click anywhere on the map to pin the reported flood location. You can also use GPS or enter coordinates below.</div>
            <div ref={mapElement} className="report-location-map" role="application" aria-label="Select flood report location on map" />
            <div className="report-map-actions">
              <span>{latitude && longitude ? `Selected: ${Number(latitude).toFixed(5)}, ${Number(longitude).toFixed(5)}` : 'No map point selected'}</span>
              <button type="button" onClick={() => { setLatitude(''); setLongitude(''); setLocationMethod('manual'); }} disabled={busy || (!latitude && !longitude)}>Clear selected point</button>
            </div>
            <div className="report-form-grid">
              <label>
                Latitude
                <input inputMode="decimal" value={latitude} onChange={(e) => { setLatitude(e.target.value); setLocationMethod('manual'); }} placeholder="7.7102" />
              </label>
              <label>
                Longitude
                <input inputMode="decimal" value={longitude} onChange={(e) => { setLongitude(e.target.value); setLocationMethod('manual'); }} placeholder="81.6924" />
              </label>
            </div>
            <label className="location-method-label">
              Location source
              <select value={locationMethod} onChange={(e) => setLocationMethod(e.target.value as LocationMethod)}>
                <option value="gps">GPS</option>
                <option value="map">Map</option>
                <option value="manual">Manual</option>
              </select>
            </label>
            <small>Coordinates are optional. If supplied, both latitude and longitude are required.</small>
          </div>

          <div className="report-form-grid">
            <label>
              Flood severity
              <select value={severity} onChange={(e) => setSeverity(e.target.value as Severity)}>
                <option value="Low">Low</option>
                <option value="Moderate">Moderate</option>
                <option value="Severe">Severe</option>
              </select>
            </label>
            <label>
              Photograph (optional, max 5 MB)
              <input type="file" accept="image/jpeg,image/png,image/webp" onChange={(e) => handlePhotoChange(e.target.files?.[0])} />
              {photo && <small>Selected: {photo.name} ({(photo.size / 1024 / 1024).toFixed(2)} MB)</small>}
              {photoPreview && <img className="report-photo-preview" src={photoPreview} alt="Selected flood evidence preview" />}
            </label>
            <label className="report-form-wide">
              Describe the flood situation
              <textarea value={description} onChange={(e) => setDescription(e.target.value)} minLength={5} maxLength={3000} rows={4} required placeholder="Describe the water level, affected road or area, time observed, and any immediate risks..." />
              <small>{description.length}/3000 characters</small>
            </label>
          </div>

          <div className="report-form-actions">
            <button type="button" className="report-cancel-button" onClick={onClose} disabled={busy}>Cancel</button>
            <button type="submit" className="report-submit-button" disabled={busy}>
              {busy ? 'Submitting report...' : 'Submit flood report'}
            </button>
          </div>
        </form>
        <p className="report-disclaimer">Please do not enter another person's private information without permission. Submissions are community reports, not official warnings.</p>
      </section>
    </div>
  );
}

export default ReportForm;
