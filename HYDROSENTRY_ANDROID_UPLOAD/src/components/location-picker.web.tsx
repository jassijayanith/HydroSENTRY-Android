
import React, { useEffect, useRef, useState } from 'react';
import { View, Text, StyleSheet } from 'react-native';
import 'leaflet/dist/leaflet.css';

interface Props {
  onSelect: (latitude: number, longitude: number) => void;
  latitude?: number | null;
  longitude?: number | null;
}

export default function LocationPicker({
  onSelect,
  latitude,
  longitude,
}: Props) {
  const mapElement = useRef<HTMLDivElement | null>(null);
  const mapInstance = useRef<any>(null);
  const markerInstance = useRef<any>(null);

  const [ready, setReady] = useState(false);

  useEffect(() => {
    let cancelled = false;

    async function initializeMap() {
      if (!mapElement.current || mapInstance.current) return;

      const L = await import('leaflet');

      if (cancelled || !mapElement.current) return;

      const center: [number, number] =
        latitude != null && longitude != null
          ? [latitude, longitude]
          : [7.7102, 81.6924];

      const map = L.map(mapElement.current).setView(center, 9);

      L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        attribution: '&copy; OpenStreetMap contributors',
        maxZoom: 19,
      }).addTo(map);

      mapInstance.current = map;

      if (latitude != null && longitude != null) {
        markerInstance.current = L.circleMarker(
          [latitude, longitude],
          {
            radius: 9,
            color: '#FFFFFF',
            weight: 3,
            fillColor: '#E54848',
            fillOpacity: 1,
          }
        ).addTo(map);
      }

      map.on('click', (event: any) => {
        const lat = event.latlng.lat;
        const lng = event.latlng.lng;

        if (markerInstance.current) {
          markerInstance.current.setLatLng([lat, lng]);
        } else {
          markerInstance.current = L.circleMarker([lat, lng], {
            radius: 9,
            color: '#FFFFFF',
            weight: 3,
            fillColor: '#E54848',
            fillOpacity: 1,
          }).addTo(map);
        }

        onSelect(lat, lng);
      });

      setReady(true);

      setTimeout(() => map.invalidateSize(), 200);
    }

    initializeMap();

    return () => {
      cancelled = true;

      if (mapInstance.current) {
        mapInstance.current.remove();
        mapInstance.current = null;
        markerInstance.current = null;
      }
    };
  }, []);

  useEffect(() => {
    if (!mapInstance.current || latitude == null || longitude == null) {
      return;
    }

    const L = require('leaflet');

    mapInstance.current.setView([latitude, longitude], 15);

    if (markerInstance.current) {
      markerInstance.current.setLatLng([latitude, longitude]);
    } else {
      markerInstance.current = L.circleMarker(
        [latitude, longitude],
        {
          radius: 9,
          color: '#FFFFFF',
          weight: 3,
          fillColor: '#E54848',
          fillOpacity: 1,
        }
      ).addTo(mapInstance.current);
    }
  }, [latitude, longitude]);

  return (
    <View style={styles.container}>
      <Text style={styles.instructions}>
        Tap anywhere on the map to select the flood location.
        You can zoom and move the map.
      </Text>

      {!ready && (
        <Text style={styles.loading}>Loading map...</Text>
      )}

      <div
        ref={mapElement}
        style={{
          width: '100%',
          height: '420px',
          borderRadius: '12px',
          zIndex: 1,
          background: '#E5EDF2',
        }}
      />

      <Text style={styles.hint}>
        Map data © OpenStreetMap contributors
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    marginTop: 12,
    marginBottom: 18,
  },
  instructions: {
    color: '#34556C',
    fontSize: 13,
    lineHeight: 20,
    marginBottom: 12,
  },
  loading: {
    color: '#174C70',
    padding: 8,
  },
  hint: {
    color: '#8292A0',
    fontSize: 10,
    marginTop: 8,
  },
});
