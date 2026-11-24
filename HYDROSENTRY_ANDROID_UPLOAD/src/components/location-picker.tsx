
import React, { useState } from 'react';
import { View, Text, TextInput, Pressable, StyleSheet } from 'react-native';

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
  const [lat, setLat] = useState(
    latitude != null ? String(latitude) : ''
  );

  const [lng, setLng] = useState(
    longitude != null ? String(longitude) : ''
  );

  const [error, setError] = useState('');

  const confirm = () => {
    const latitudeValue = Number(lat);
    const longitudeValue = Number(lng);

    if (
      !lat.trim() ||
      !lng.trim() ||
      !Number.isFinite(latitudeValue) ||
      !Number.isFinite(longitudeValue) ||
      latitudeValue < -90 ||
      latitudeValue > 90 ||
      longitudeValue < -180 ||
      longitudeValue > 180
    ) {
      setError('Enter valid latitude and longitude values.');
      return;
    }

    setError('');
    onSelect(latitudeValue, longitudeValue);
  };

  return (
    <View style={styles.container}>
      <Text style={styles.title}>Enter map coordinates</Text>

      <Text style={styles.description}>
        Enter the latitude and longitude of the flood location.
        GPS detection is also available on supported devices.
      </Text>

      <Text style={styles.label}>Latitude</Text>
      <TextInput
        style={styles.input}
        value={lat}
        onChangeText={setLat}
        keyboardType="numeric"
        placeholder="Example: 7.710200"
      />

      <Text style={styles.label}>Longitude</Text>
      <TextInput
        style={styles.input}
        value={lng}
        onChangeText={setLng}
        keyboardType="numeric"
        placeholder="Example: 81.692400"
      />

      {!!error && <Text style={styles.error}>{error}</Text>}

      <Pressable style={styles.button} onPress={confirm}>
        <Text style={styles.buttonText}>CONFIRM COORDINATES</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    padding: 15,
    backgroundColor: '#E6F0F6',
    borderRadius: 12,
    marginTop: 12,
  },
  title: {
    fontWeight: '900',
    color: '#174C70',
    fontSize: 15,
  },
  description: {
    color: '#526B7F',
    fontSize: 12,
    lineHeight: 19,
    marginVertical: 12,
  },
  label: {
    color: '#344F66',
    fontWeight: '700',
    marginTop: 10,
    marginBottom: 7,
  },
  input: {
    backgroundColor: '#FFFFFF',
    borderWidth: 1,
    borderColor: '#DCE5ED',
    borderRadius: 8,
    padding: 13,
    color: '#19364F',
  },
  button: {
    backgroundColor: '#174C70',
    padding: 14,
    borderRadius: 8,
    alignItems: 'center',
    marginTop: 16,
  },
  buttonText: {
    color: '#FFFFFF',
    fontWeight: '900',
    fontSize: 12,
  },
  error: {
    color: '#C0392B',
    marginTop: 10,
  },
});
