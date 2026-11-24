import React, { useCallback, useState } from 'react';
import { ActivityIndicator, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { getQueuedReports, type QueuedReport } from '../lib/offline-reports';
import { syncPendingReports } from '../lib/report-sync';

type Filter = 'ALL' | 'PENDING' | 'FAILED' | 'SYNCED';

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function statusColor(status: QueuedReport['sync_status']) {
  if (status === 'SYNCED') return '#167A4A';
  if (status === 'FAILED') return '#B83A35';
  if (status === 'SYNCING') return '#A66B0A';
  return '#27658B';
}

export default function OfflineReportsScreen() {
  const router = useRouter();
  const [reports, setReports] = useState<QueuedReport[]>([]);
  const [filter, setFilter] = useState<Filter>('ALL');
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [loadError, setLoadError] = useState('');

  const loadReports = useCallback(async () => {
    try {
      setLoadError('');
      setReports(await getQueuedReports());
    } catch (error) {
      console.error('[FloodLens queue] Load error:', error);
      setLoadError(error instanceof Error ? error.message : 'Could not read offline database.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useFocusEffect(useCallback(() => {
    void loadReports();
    return undefined;
  }, [loadReports]));

  const refresh = async () => {
    setRefreshing(true);
    await loadReports();
  };

  const retry = async () => {
    if (retrying) return;
    setRetrying(true);
    try {
      await syncPendingReports();
      await loadReports();
    } finally {
      setRetrying(false);
    }
  };

  const counts = {
    ALL: reports.length,
    PENDING: reports.filter(r => r.sync_status === 'PENDING').length,
    FAILED: reports.filter(r => r.sync_status === 'FAILED').length,
    SYNCED: reports.filter(r => r.sync_status === 'SYNCED').length,
  };
  const visible = filter === 'ALL' ? reports : reports.filter(r => r.sync_status === filter);

  return (
    <View style={styles.screen}>
      <ScrollView
        contentContainerStyle={styles.container}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={refresh} />}
      >
        <Pressable onPress={() => router.back()}><Text style={styles.back}>‹ Back to dashboard</Text></Pressable>
        <Text style={styles.title}>Offline Reports</Text>
        <Text style={styles.subtitle}>Reports saved on this device and their synchronization status.</Text>

        <View style={styles.summaryRow}>
          <View style={styles.summaryCard}><Text style={styles.summaryNumber}>{counts.PENDING}</Text><Text style={styles.summaryLabel}>Pending</Text></View>
          <View style={styles.summaryCard}><Text style={[styles.summaryNumber, { color: '#B83A35' }]}>{counts.FAILED}</Text><Text style={styles.summaryLabel}>Failed</Text></View>
          <View style={styles.summaryCard}><Text style={[styles.summaryNumber, { color: '#167A4A' }]}>{counts.SYNCED}</Text><Text style={styles.summaryLabel}>Synced</Text></View>
        </View>

        <Pressable style={[styles.retryButton, retrying && styles.disabled]} onPress={() => void retry()} disabled={retrying}>
          {retrying ? <ActivityIndicator color="#FFFFFF" /> : <Text style={styles.retryText}>RETRY PENDING AND FAILED REPORTS</Text>}
        </Pressable>
        <Text style={styles.helper}>Retry requires a connection to your FloodLens backend. Reports and photographs remain stored locally until synchronization succeeds.</Text>

        <View style={styles.filters}>
          {(['ALL', 'PENDING', 'FAILED', 'SYNCED'] as Filter[]).map(value => (
            <Pressable key={value} onPress={() => setFilter(value)} style={[styles.filterButton, filter === value && styles.filterSelected]}>
              <Text style={[styles.filterText, filter === value && styles.filterTextSelected]}>{value} ({counts[value]})</Text>
            </Pressable>
          ))}
        </View>

        {loading ? <ActivityIndicator size="large" color="#174C70" style={styles.loader} /> :
          loadError ? (
            <View style={styles.emptyCard}>
              <Text style={styles.errorTitle}>Could not load offline reports</Text>
              <Text style={styles.emptyText}>{loadError}</Text>
              <Pressable style={styles.smallButton} onPress={() => void loadReports()}><Text style={styles.smallButtonText}>TRY AGAIN</Text></Pressable>
            </View>
          ) : visible.length === 0 ? (
            <View style={styles.emptyCard}>
              <Text style={styles.emptyTitle}>No reports in this category</Text>
              <Text style={styles.emptyText}>Saved reports will appear here. Pull down to refresh.</Text>
            </View>
          ) : visible.map(item => (
            <View key={item.client_id} style={styles.reportCard}>
              <View style={styles.cardTop}>
                <Text style={styles.district}>{item.payload.district}</Text>
                <View style={[styles.statusBadge, { backgroundColor: statusColor(item.sync_status) }]}><Text style={styles.statusText}>{item.sync_status}</Text></View>
              </View>
              <Text style={styles.location}>{item.payload.location_name}</Text>
              <Text style={styles.description} numberOfLines={3}>{item.payload.description}</Text>
              <View style={styles.metaRow}><Text style={styles.metaLabel}>Severity</Text><Text style={styles.metaValue}>{item.payload.severity}</Text></View>
              <View style={styles.metaRow}><Text style={styles.metaLabel}>Photograph</Text><Text style={styles.metaValue}>{item.photo_uri ? 'Attached locally' : 'Not attached'}</Text></View>
              <View style={styles.metaRow}><Text style={styles.metaLabel}>Created</Text><Text style={styles.metaValue}>{formatDate(item.created_at)}</Text></View>
              <View style={styles.idBlock}><Text style={styles.metaLabel}>Local ID</Text><Text selectable style={styles.idText}>{item.client_id}</Text></View>
              {item.server_reference && <View style={styles.idBlock}><Text style={styles.metaLabel}>Server reference</Text><Text selectable style={styles.referenceText}>{item.server_reference}</Text></View>}
              {item.last_error && <View style={styles.errorBlock}><Text style={styles.errorTitle}>Last synchronization error</Text><Text selectable style={styles.errorText}>{item.last_error}</Text></View>}
            </View>
          ))
        }
        <Text style={styles.footer}>FloodLens AI · Offline-first community reporting</Text>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#F2F6FA' },
  container: { width: '100%', maxWidth: 850, alignSelf: 'center', padding: 20, paddingBottom: 48 },
  back: { color: '#17618A', fontWeight: 'bold', marginBottom: 22 },
  title: { color: '#102B46', fontSize: 29, fontWeight: '900' },
  subtitle: { color: '#65798C', marginTop: 7, lineHeight: 21 },
  summaryRow: { flexDirection: 'row', gap: 9, marginTop: 22 },
  summaryCard: { flex: 1, backgroundColor: '#FFFFFF', borderRadius: 11, borderWidth: 1, borderColor: '#E0E8EF', padding: 13 },
  summaryNumber: { color: '#174C70', fontSize: 25, fontWeight: '900' },
  summaryLabel: { color: '#65798C', fontSize: 11, marginTop: 4 },
  retryButton: { backgroundColor: '#174C70', padding: 16, borderRadius: 10, alignItems: 'center', marginTop: 18 },
  disabled: { opacity: 0.65 },
  retryText: { color: '#FFFFFF', fontWeight: '900', fontSize: 12 },
  helper: { color: '#65798C', fontSize: 11, lineHeight: 17, marginTop: 9 },
  filters: { flexDirection: 'row', flexWrap: 'wrap', gap: 7, marginTop: 22, marginBottom: 14 },
  filterButton: { borderWidth: 1, borderColor: '#D7E1E9', backgroundColor: '#FFFFFF', paddingVertical: 9, paddingHorizontal: 11, borderRadius: 20 },
  filterSelected: { backgroundColor: '#174C70', borderColor: '#174C70' },
  filterText: { color: '#52677B', fontSize: 10, fontWeight: '800' },
  filterTextSelected: { color: '#FFFFFF' },
  loader: { marginTop: 35 },
  emptyCard: { backgroundColor: '#FFFFFF', borderRadius: 12, padding: 22, alignItems: 'center', marginTop: 8 },
  emptyTitle: { color: '#19364F', fontWeight: '800', fontSize: 15 },
  emptyText: { color: '#738395', fontSize: 12, lineHeight: 19, textAlign: 'center', marginTop: 8 },
  smallButton: { backgroundColor: '#174C70', padding: 11, borderRadius: 8, marginTop: 13 },
  smallButtonText: { color: '#FFFFFF', fontSize: 11, fontWeight: '900' },
  reportCard: { backgroundColor: '#FFFFFF', borderRadius: 13, padding: 16, borderWidth: 1, borderColor: '#E0E8EF', marginBottom: 12 },
  cardTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10 },
  district: { color: '#19364F', fontSize: 16, fontWeight: '900', flex: 1 },
  statusBadge: { paddingHorizontal: 10, paddingVertical: 6, borderRadius: 20 },
  statusText: { color: '#FFFFFF', fontSize: 9, fontWeight: '900' },
  location: { color: '#174C70', fontWeight: '700', marginTop: 8 },
  description: { color: '#65798C', fontSize: 12, lineHeight: 18, marginTop: 7 },
  metaRow: { flexDirection: 'row', justifyContent: 'space-between', gap: 12, marginTop: 10 },
  metaLabel: { color: '#81909D', fontSize: 11 },
  metaValue: { color: '#425A70', fontSize: 11, fontWeight: '700', textAlign: 'right', flex: 1 },
  idBlock: { borderTopWidth: 1, borderTopColor: '#EDF1F4', paddingTop: 10, marginTop: 11 },
  idText: { color: '#52677B', fontSize: 11, marginTop: 4 },
  referenceText: { color: '#167A4A', fontWeight: '900', fontSize: 13, marginTop: 4 },
  errorBlock: { backgroundColor: '#FFF0EF', padding: 11, borderRadius: 8, marginTop: 12 },
  errorTitle: { color: '#A12F2A', fontSize: 11, fontWeight: '900' },
  errorText: { color: '#8C3935', fontSize: 11, lineHeight: 16, marginTop: 5 },
  footer: { textAlign: 'center', color: '#8795A3', fontSize: 10, marginTop: 25 },
});
