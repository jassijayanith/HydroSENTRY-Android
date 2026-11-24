import { useEffect } from 'react';
import { AppState } from 'react-native';
import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { getOfflineDatabase } from '../lib/offline-reports';
import { syncPendingReports, watchNetworkAndSync } from '../lib/report-sync';

export default function RootLayout() {
  useEffect(() => {
    let stopWatchingNetwork: (() => void) | undefined;
    let cleanupAppState: (() => void) | undefined;
    let mounted = true;

    const startOfflineServices = async () => {
      try {
        await getOfflineDatabase();
        if (!mounted) return;
        stopWatchingNetwork = watchNetworkAndSync();
        const subscription = AppState.addEventListener('change', state => {
          if (state === 'active') void syncPendingReports();
        });
        cleanupAppState = () => subscription.remove();
      } catch (error) {
        console.error('FloodLens offline services could not start:', error);
      }
    };

    void startOfflineServices();
    return () => {
      mounted = false;
      stopWatchingNetwork?.();
      cleanupAppState?.();
    };
  }, []);

  return (
    <>
      <StatusBar style="dark" />
      <Stack screenOptions={{ headerShown: false, animation: 'slide_from_right' }}>
        <Stack.Screen name="index" />
        <Stack.Screen name="report" />
        <Stack.Screen name="explore" />
        <Stack.Screen name="queue" />
      </Stack>
    </>
  );
}
