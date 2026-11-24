import React, { useState, useEffect } from 'react';
import {
  View,
  Text,
  TextInput,
  ScrollView,
  Pressable,
  StyleSheet,
  Alert,
  ActivityIndicator,
  Image,
} from 'react-native';
import { useRouter } from 'expo-router';
import * as Location from 'expo-location';
import * as ImagePicker from 'expo-image-picker';
import * as FileSystem from 'expo-file-system/legacy';
import LocationPicker from '@/components/location-picker';
import {
  createClientId,
  enqueueReport,
  getQueuedReports,
  persistPhoto,
  type FloodReportPayload,
} from '../lib/offline-reports';
import { syncPendingReports } from '../lib/report-sync';

interface FieldProps {
  label: string;
  value: string;
  onChangeText: (value: string) => void;
  placeholder: string;
  multiline?: boolean;
  keyboardType?: any;
}

function Field({
  label,
  value,
  onChangeText,
  placeholder,
  multiline = false,
  keyboardType = 'default',
}: FieldProps) {
  return (
    <View style={styles.field}>
      <Text style={styles.label}>{label}</Text>
      <TextInput
        style={[styles.input, multiline && styles.multiline]}
        value={value}
        onChangeText={onChangeText}
        placeholder={placeholder}
        placeholderTextColor="#91A0AE"
        multiline={multiline}
        keyboardType={keyboardType}
        blurOnSubmit={false}
      />
    </View>
  );
}

export default function ReportScreen() {
  const router = useRouter();

  const [reporterType, setReporterType] = useState<'Guest' | 'Registered'>('Guest');
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [district, setDistrict] = useState('');
  const [location, setLocation] = useState('');
  const [description, setDescription] = useState('');
  const [severity, setSeverity] = useState<'Low' | 'Moderate' | 'Severe'>('Moderate');

  const [gps, setGps] = useState<{
    latitude: number;
    longitude: number;
  } | null>(null);

  const [gpsStatus, setGpsStatus] = useState('Location not detected');
  const [gpsLoading, setGpsLoading] = useState(false);
  const [locationMethod, setLocationMethod] = useState<'gps' | 'map' | 'manual'>('manual');
  const [showMap, setShowMap] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [photo, setPhoto] = useState<ImagePicker.ImagePickerAsset | null>(null);
  const [photoBusy, setPhotoBusy] = useState(false);

  const detectLocation = async () => {
    if (gpsLoading) return;

    setGpsLoading(true);
    setGpsStatus('Searching for device location...');

    try {
      const permission = await Location.requestForegroundPermissionsAsync();

      if (!permission.granted) {
        setGpsStatus('Permission denied. Use manual location or map.');
        return;
      }

      const enabled = await Location.hasServicesEnabledAsync();

      if (!enabled) {
        setGpsStatus('Device location services are disabled.');
        return;
      }

      const position = await Promise.race([
        Location.getCurrentPositionAsync({
          accuracy: Location.Accuracy.Balanced,
        }),
        new Promise<never>((_, reject) =>
          setTimeout(() => reject(new Error('Location timeout')), 15000)
        ),
      ]);

      setGps({
        latitude: position.coords.latitude,
        longitude: position.coords.longitude,
      });

      setLocationMethod('gps');
      setShowMap(false);
      setGpsStatus('GPS location detected successfully.');
    } catch (error) {
      console.log('GPS error:', error);
      setGpsStatus('GPS unavailable. Select a location manually.');
    } finally {
      setGpsLoading(false);
    }
  };

  useEffect(() => {
    void detectLocation();
  }, []);

  const selectMapLocation = (latitude: number, longitude: number) => {
    setGps({ latitude, longitude });
    setLocationMethod('map');
    setGpsStatus('Map location selected successfully.');
  };

  const choosePhoto = async (source: 'camera' | 'library') => {
    if (photoBusy) return;
    setPhotoBusy(true);

    try {
      if (source === 'camera') {
        const permission = await ImagePicker.requestCameraPermissionsAsync();
        if (!permission.granted) {
          Alert.alert('Camera permission', 'Allow camera access to take a flood photograph.');
          return;
        }
      } else {
        const permission = await ImagePicker.requestMediaLibraryPermissionsAsync();
        if (!permission.granted) {
          Alert.alert('Photo permission', 'Allow photo library access to select a photograph.');
          return;
        }
      }

      const options: ImagePicker.ImagePickerOptions = {
        mediaTypes: ['images'],
        allowsEditing: false,
        quality: 0.65,
        exif: false,
      };

      const result = source === 'camera'
        ? await ImagePicker.launchCameraAsync(options)
        : await ImagePicker.launchImageLibraryAsync(options);

      if (result.canceled || !result.assets?.length) return;

      const selected = result.assets[0];
      if (selected.fileSize && selected.fileSize > 5 * 1024 * 1024) {
        Alert.alert('Photo too large', 'Please select a photograph smaller than 5 MB.');
        return;
      }

      setPhoto(selected);
    } catch (error) {
      console.error('Photo selection error:', error);
      Alert.alert('Photo error', 'The photograph could not be selected.');
    } finally {
      setPhotoBusy(false);
    }
  };

  const submitReport = async () => {
    if (submitting) return;

    if (!location.trim() || !description.trim() || !district.trim()) {
      Alert.alert(
        'Missing information',
        'Please enter the district, flood location and description.'
      );
      return;
    }

    if (reporterType === 'Registered' && !phone.trim()) {
      Alert.alert('Required', 'Please enter your phone number.');
      return;
    }

    setSubmitting(true);
    let clientId: string | null = null;

    try {
      clientId = createClientId();

      const reportData: FloodReportPayload = {
        client_id: clientId,
        reporter_type: reporterType,
        reporter_name: name.trim() || null,
        phone: reporterType === 'Registered' ? phone.trim() : null,
        district: district.trim(),
        location_name: location.trim(),
        latitude: gps?.latitude ?? null,
        longitude: gps?.longitude ?? null,
        location_method: locationMethod,
        severity,
        description: description.trim(),
      };

      // Copy the selected image to persistent app storage before queuing.
      let savedPhotoUri: string | null = null;
      if (photo) {
        savedPhotoUri = await persistPhoto(
          photo.uri,
          clientId,
          photo.mimeType,
          photo.fileName
        );
      }

      // Save first. Network availability is not required for this step.
      await enqueueReport(reportData, savedPhotoUri);

      // Try immediately. If offline or server unavailable, it remains queued.
      await syncPendingReports();

      const queue = await getQueuedReports();
      const saved = queue.find(item => item.client_id === clientId);

      if (saved?.sync_status === 'SYNCED' && saved.server_reference) {
        Alert.alert(
          'Flood report submitted!',
          `Reference: ${saved.server_reference}\n\nYour report and photograph were received by the server.`,
          [{ text: 'OK', onPress: () => router.back() }]
        );
      } else {
        Alert.alert(
          'Report saved on this device',
          `Your report is safely stored and waiting to sync.\n\nLocal ID: ${clientId}\n\nStatus: ${saved?.sync_status ?? 'PENDING'}\n\nKeep the app installed. It will retry when internet connectivity returns.`,
          [{ text: 'OK', onPress: () => router.back() }]
        );
      }
    } catch (error) {
      console.error('Local report save error:', error);

      // If local saving failed, do not claim that the report was saved.
      Alert.alert(
        'Could not save report',
        error instanceof Error
          ? error.message
          : 'The report could not be saved on this device. Please try again.'
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <View style={styles.screen}>
      <ScrollView
        contentContainerStyle={styles.container}
        keyboardShouldPersistTaps="handled"
      >
        <Pressable onPress={() => router.back()}>
          <Text style={styles.back}>‹ Back to dashboard</Text>
        </Pressable>

        <Text style={styles.heading}>Report a Flood</Text>
        <Text style={styles.subtitle}>
          Help protect your community by sharing flood information.
        </Text>

        <View style={styles.info}>
          <Text style={styles.infoText}>
            Reports remain UNVERIFIED until reviewed by an authorised administrator.
          </Text>
        </View>

        <Text style={styles.section}>REPORTING METHOD</Text>

        <View style={styles.options}>
          {(['Guest', 'Registered'] as const).map(item => (
            <Pressable
              key={item}
              onPress={() => setReporterType(item)}
              style={[styles.option, reporterType === item && styles.selected]}
            >
              <Text style={[styles.optionText, reporterType === item && styles.selectedText]}>
                {item === 'Guest' ? 'Continue as Guest' : 'Registered User'}
              </Text>
            </Pressable>
          ))}
        </View>

        <Text style={styles.section}>YOUR INFORMATION</Text>

        <Field
          label="Name (optional for guests)"
          value={name}
          onChangeText={setName}
          placeholder="Enter your name"
        />

        {reporterType === 'Registered' && (
          <Field
            label="Phone number"
            value={phone}
            onChangeText={setPhone}
            placeholder="Enter phone number"
            keyboardType="phone-pad"
          />
        )}

        <Text style={styles.section}>FLOOD LOCATION</Text>

        <Field
          label="District"
          value={district}
          onChangeText={setDistrict}
          placeholder="Example: Batticaloa"
        />

        <Field
          label="Town, village or landmark *"
          value={location}
          onChangeText={setLocation}
          placeholder="Enter the flood location"
        />

        <Text style={styles.label}>SELECT LOCATION METHOD</Text>

        <View style={styles.methodList}>
          <Pressable
            style={[styles.methodButton, locationMethod === 'gps' && styles.methodSelected]}
            onPress={detectLocation}
            disabled={gpsLoading}
          >
            {gpsLoading ? (
              <ActivityIndicator color="#FFFFFF" />
            ) : (
              <Text style={[styles.methodText, locationMethod === 'gps' && styles.methodTextSelected]}>
                USE MY GPS LOCATION
              </Text>
            )}
          </Pressable>

          <Pressable
            style={[styles.methodButton, showMap && styles.methodSelected]}
            onPress={() => setShowMap(!showMap)}
          >
            <Text style={[styles.methodText, showMap && styles.methodTextSelected]}>
              SELECT LOCATION ON MAP
            </Text>
          </Pressable>

          <Pressable
            style={[styles.methodButton, locationMethod === 'manual' && styles.methodSelected]}
            onPress={() => {
              setLocationMethod('manual');
              setShowMap(false);
            }}
          >
            <Text style={[styles.methodText, locationMethod === 'manual' && styles.methodTextSelected]}>
              ENTER LOCATION MANUALLY
            </Text>
          </Pressable>
        </View>

        <Text style={styles.gpsStatus}>{gpsStatus}</Text>

        {showMap && (
          <LocationPicker
            latitude={gps?.latitude}
            longitude={gps?.longitude}
            onSelect={selectMapLocation}
          />
        )}

        {gps && (
          <View style={styles.coordinates}>
            <Text style={styles.coordinateTitle}>SELECTED COORDINATES</Text>
            <Text style={styles.coordinateText}>Latitude: {gps.latitude.toFixed(6)}</Text>
            <Text style={styles.coordinateText}>Longitude: {gps.longitude.toFixed(6)}</Text>
            <Pressable onPress={() => setGps(null)}>
              <Text style={styles.removeCoordinates}>Remove coordinates</Text>
            </Pressable>
          </View>
        )}

        <Text style={styles.section}>FLOOD SEVERITY</Text>

        <View style={styles.options}>
          {(['Low', 'Moderate', 'Severe'] as const).map(item => (
            <Pressable
              key={item}
              onPress={() => setSeverity(item)}
              style={[styles.severity, severity === item && styles.selected]}
            >
              <Text style={[styles.optionText, severity === item && styles.selectedText]}>
                {item}
              </Text>
            </Pressable>
          ))}
        </View>

        <Field
          label="Describe the situation *"
          value={description}
          onChangeText={setDescription}
          placeholder="Describe water levels, affected roads, houses or damage..."
          multiline
        />

        <View style={styles.photoBox}>
          <Text style={styles.comingTitle}>FLOOD PHOTOGRAPH</Text>
          <Text style={styles.photoHint}>
            Attach one JPEG, PNG or WebP photograph. It will be saved on this device until upload succeeds.
          </Text>

          <View style={styles.photoActions}>
            <Pressable
              style={styles.photoButton}
              onPress={() => void choosePhoto('camera')}
              disabled={photoBusy}
            >
              <Text style={styles.photoButtonText}>TAKE PHOTO</Text>
            </Pressable>
            <Pressable
              style={styles.photoButton}
              onPress={() => void choosePhoto('library')}
              disabled={photoBusy}
            >
              <Text style={styles.photoButtonText}>CHOOSE PHOTO</Text>
            </Pressable>
          </View>

          {photoBusy && <ActivityIndicator color="#174C70" />}

          {photo && (
            <View style={styles.previewWrap}>
              <Image source={{ uri: photo.uri }} style={styles.photoPreview} />
              <View style={styles.previewDetails}>
                <Text style={styles.photoName} numberOfLines={2}>
                  {photo.fileName || 'Selected flood photograph'}
                </Text>
                <Text style={styles.photoHint}>
                  {photo.fileSize ? `${(photo.fileSize / 1024 / 1024).toFixed(2)} MB` : 'Photo selected'}
                </Text>
                <Pressable onPress={() => setPhoto(null)}>
                  <Text style={styles.removeCoordinates}>Remove photograph</Text>
                </Pressable>
              </View>
            </View>
          )}
        </View>

        <View style={styles.offlineInfo}>
          <Text style={styles.comingTitle}>OFFLINE REPORTING ENABLED</Text>
          <Text style={styles.photoHint}>
            Your report is saved locally before upload. Pending reports are retried when internet connectivity returns. A report is marked Synced only after server confirmation.
          </Text>
        </View>

        <Pressable
          style={[styles.submit, submitting && styles.submitDisabled]}
          onPress={submitReport}
          disabled={submitting}
        >
          {submitting ? (
            <ActivityIndicator color="#172D40" />
          ) : (
            <Text style={styles.submitText}>SAVE AND SUBMIT FLOOD REPORT</Text>
          )}
        </Pressable>

        <Text style={styles.footer}>
          FLOODLENS AI · COMMUNITY FLOOD INTELLIGENCE
        </Text>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#F2F6FA' },
  container: {
    width: '100%',
    maxWidth: 800,
    alignSelf: 'center',
    padding: 22,
    paddingBottom: 50,
  },
  back: { color: '#17618A', fontWeight: 'bold', marginBottom: 25 },
  heading: { color: '#102B46', fontSize: 30, fontWeight: '900' },
  subtitle: { color: '#65798C', marginTop: 8, lineHeight: 22 },
  info: {
    backgroundColor: '#FFF3D8',
    padding: 15,
    borderRadius: 10,
    marginTop: 22,
  },
  infoText: { color: '#79561B', fontSize: 12, lineHeight: 19 },
  section: {
    color: '#174C70',
    fontSize: 12,
    fontWeight: '900',
    letterSpacing: 1,
    marginTop: 27,
    marginBottom: 14,
  },
  options: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 9,
    marginBottom: 18,
  },
  option: {
    backgroundColor: '#FFFFFF',
    padding: 14,
    borderRadius: 9,
    borderWidth: 1,
    borderColor: '#DCE5ED',
    flexGrow: 1,
  },
  selected: { backgroundColor: '#174C70', borderColor: '#174C70' },
  optionText: {
    color: '#425A70',
    fontWeight: '700',
    textAlign: 'center',
  },
  selectedText: { color: '#FFFFFF' },
  field: { marginBottom: 17 },
  label: { color: '#344F66', fontWeight: '700', marginBottom: 9 },
  input: {
    backgroundColor: '#FFFFFF',
    borderWidth: 1,
    borderColor: '#DCE5ED',
    borderRadius: 9,
    padding: 15,
    fontSize: 14,
    color: '#19364F',
  },
  multiline: { height: 120, textAlignVertical: 'top' },
  methodList: { gap: 10, marginBottom: 12 },
  methodButton: {
    backgroundColor: '#FFFFFF',
    borderWidth: 1,
    borderColor: '#DCE5ED',
    padding: 15,
    borderRadius: 9,
    alignItems: 'center',
  },
  methodSelected: { backgroundColor: '#174C70', borderColor: '#174C70' },
  methodText: { color: '#174C70', fontWeight: '900', fontSize: 12 },
  methodTextSelected: { color: '#FFFFFF' },
  gpsStatus: { color: '#526B7F', fontSize: 12, marginTop: 8 },
  coordinates: {
    backgroundColor: '#E2F3EA',
    padding: 15,
    borderRadius: 9,
    marginTop: 12,
  },
  coordinateTitle: {
    color: '#216342',
    fontWeight: '900',
    fontSize: 11,
    marginBottom: 8,
  },
  coordinateText: { color: '#345D48', fontSize: 13, marginTop: 4 },
  removeCoordinates: {
    color: '#B03A32',
    fontSize: 12,
    marginTop: 10,
    fontWeight: 'bold',
  },
  severity: {
    backgroundColor: '#FFFFFF',
    borderWidth: 1,
    borderColor: '#DCE5ED',
    paddingVertical: 13,
    paddingHorizontal: 17,
    borderRadius: 9,
  },
  photoBox: {
    backgroundColor: '#E6F0F6',
    padding: 17,
    borderRadius: 12,
    marginTop: 12,
    gap: 12,
  },
  comingTitle: { color: '#174C70', fontWeight: '900', fontSize: 12 },
  photoHint: { color: '#526B7F', fontSize: 13, lineHeight: 19 },
  photoActions: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
  photoButton: {
    backgroundColor: '#174C70',
    paddingVertical: 13,
    paddingHorizontal: 16,
    borderRadius: 9,
  },
  photoButtonText: { color: '#FFFFFF', fontWeight: '900', fontSize: 11 },
  previewWrap: {
    flexDirection: 'row',
    gap: 12,
    alignItems: 'center',
    backgroundColor: '#FFFFFF',
    padding: 10,
    borderRadius: 9,
  },
  photoPreview: { width: 88, height: 88, borderRadius: 7, backgroundColor: '#DCE5ED' },
  previewDetails: { flex: 1 },
  photoName: { color: '#19364F', fontWeight: '700', fontSize: 12 },
  offlineInfo: {
    backgroundColor: '#E2F3EA',
    padding: 16,
    borderRadius: 10,
    marginTop: 15,
    gap: 8,
  },
  submit: {
    backgroundColor: '#F4B942',
    padding: 18,
    borderRadius: 10,
    alignItems: 'center',
    marginTop: 23,
  },
  submitDisabled: { opacity: 0.65 },
  submitText: { color: '#172D40', fontWeight: '900', textAlign: 'center' },
  footer: {
    color: '#8292A0',
    textAlign: 'center',
    fontSize: 10,
    marginTop: 30,
  },
});
