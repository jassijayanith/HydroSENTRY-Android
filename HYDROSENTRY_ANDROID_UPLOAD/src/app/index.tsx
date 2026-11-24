import { useRouter } from 'expo-router';
import React, { useState } from 'react';
import { View, Text, ScrollView, Pressable, StyleSheet, StatusBar } from 'react-native';

export default function HomeScreen() {
  const router = useRouter();
  const [message] = useState('Your community flood intelligence dashboard is ready.');

  return (
    <View style={styles.screen}>
      <StatusBar barStyle="light-content" />
      <ScrollView contentContainerStyle={styles.container}>
        <View style={styles.header}>
          <View>
            <Text style={styles.brand}>FLOODLENS AI</Text>
            <Text style={styles.tagline}>Community Flood Intelligence</Text>
          </View>
          <View style={styles.liveBadge}>
            <View style={styles.dot} />
            <Text style={styles.liveText}>SYSTEM ONLINE</Text>
          </View>
        </View>

        <View style={styles.hero}>
          <Text style={styles.eyebrow}>EASTERN PROVINCE • SRI LANKA</Text>
          <Text style={styles.heroTitle}>See the risk.{'\n'}Share the warning.</Text>
          <Text style={styles.heroDescription}>
            Help your community respond to floods through real-time reporting, location intelligence and AI.
          </Text>
          <Pressable style={styles.primaryButton} onPress={() => router.push('/report')}>
            <Text style={styles.primaryButtonText}>+ REPORT A FLOOD</Text>
          </Pressable>
          <Pressable style={styles.queueButton} onPress={() => router.push('/queue')}>
            <Text style={styles.queueButtonText}>OFFLINE REPORTS & SYNC STATUS</Text>
          </Pressable>
        </View>

        <Text style={styles.sectionTitle}>COMMUNITY OVERVIEW</Text>
        <View style={styles.stats}>
          <View style={styles.statCard}><Text style={styles.statNumber}>--</Text><Text style={styles.statLabel}>Flood Reports</Text></View>
          <View style={styles.statCard}><Text style={styles.statNumber}>--</Text><Text style={styles.statLabel}>Areas Monitored</Text></View>
          <View style={styles.statCard}><Text style={styles.statNumber}>--</Text><Text style={styles.statLabel}>Verified Reports</Text></View>
        </View>

        <Text style={styles.sectionTitle}>FLOOD INTELLIGENCE</Text>
        <View style={styles.featureCard}>
          <Text style={styles.featureIcon}>🗺️</Text>
          <View style={styles.featureContent}><Text style={styles.featureTitle}>Community Flood Map</Text><Text style={styles.featureDescription}>View reported flood locations and affected areas.</Text></View>
          <Text style={styles.arrow}>›</Text>
        </View>
        <View style={styles.featureCard}>
          <Text style={styles.featureIcon}>🤖</Text>
          <View style={styles.featureContent}><Text style={styles.featureTitle}>AI Risk Analysis</Text><Text style={styles.featureDescription}>Analyse incoming reports and identify possible hotspots.</Text></View>
          <Text style={styles.arrow}>›</Text>
        </View>
        <View style={styles.featureCard}>
          <Text style={styles.featureIcon}>📢</Text>
          <View style={styles.featureContent}><Text style={styles.featureTitle}>Community Alerts</Text><Text style={styles.featureDescription}>Access community reports and relevant safety information.</Text></View>
          <Text style={styles.arrow}>›</Text>
        </View>

        <View style={styles.notice}>
          <Text style={styles.noticeTitle}>PROJECT STATUS</Text>
          <Text style={styles.noticeText}>{message}</Text>
        </View>
        <Text style={styles.footer}>FLOODLENS AI · AI HORIZON 2026</Text>
        <Text style={styles.disclaimer}>Experimental community intelligence platform. Not a replacement for official government warnings.</Text>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#F2F6FA' },
  container: { width: '100%', maxWidth: 1100, alignSelf: 'center', padding: 22, paddingBottom: 50 },
  header: { backgroundColor: '#102B46', padding: 22, borderRadius: 16, flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 },
  brand: { color: '#FFFFFF', fontSize: 23, fontWeight: '900', letterSpacing: 2 },
  tagline: { color: '#B8D2E8', fontSize: 12, marginTop: 5 },
  liveBadge: { backgroundColor: '#21435A', paddingHorizontal: 12, paddingVertical: 9, borderRadius: 20, flexDirection: 'row', alignItems: 'center', gap: 7 },
  dot: { width: 8, height: 8, borderRadius: 5, backgroundColor: '#54DBA1' },
  liveText: { color: '#FFFFFF', fontSize: 10, fontWeight: 'bold' },
  hero: { backgroundColor: '#174C70', marginTop: 20, padding: 30, borderRadius: 18 },
  eyebrow: { color: '#9ED9F5', fontSize: 11, fontWeight: 'bold', letterSpacing: 1.5 },
  heroTitle: { color: '#FFFFFF', fontSize: 38, fontWeight: '900', marginTop: 15, lineHeight: 46 },
  heroDescription: { color: '#D5E8F4', fontSize: 15, lineHeight: 24, marginTop: 12, maxWidth: 540 },
  primaryButton: { backgroundColor: '#F4B942', paddingVertical: 15, paddingHorizontal: 22, borderRadius: 9, alignSelf: 'flex-start', marginTop: 24 },
  primaryButtonText: { color: '#172D40', fontWeight: '900', fontSize: 13 },
  queueButton: { backgroundColor: '#FFFFFF', paddingVertical: 14, paddingHorizontal: 20, borderRadius: 9, alignSelf: 'flex-start', marginTop: 11, borderWidth: 1, borderColor: '#C6DCEB' },
  queueButtonText: { color: '#174C70', fontWeight: '900', fontSize: 12 },
  sectionTitle: { color: '#52677B', fontSize: 12, fontWeight: '900', letterSpacing: 1.4, marginTop: 30, marginBottom: 13 },
  stats: { flexDirection: 'row', flexWrap: 'wrap', gap: 12 },
  statCard: { backgroundColor: '#FFFFFF', borderRadius: 13, padding: 20, flexGrow: 1, flexBasis: 170, borderWidth: 1, borderColor: '#E2EAF0' },
  statNumber: { color: '#174C70', fontSize: 30, fontWeight: '900' },
  statLabel: { color: '#64778A', fontSize: 12, marginTop: 5 },
  featureCard: { backgroundColor: '#FFFFFF', borderRadius: 13, padding: 18, marginBottom: 11, flexDirection: 'row', alignItems: 'center', borderWidth: 1, borderColor: '#E2EAF0', gap: 14 },
  featureIcon: { fontSize: 27 },
  featureContent: { flex: 1 },
  featureTitle: { color: '#19364F', fontSize: 15, fontWeight: '800' },
  featureDescription: { color: '#738395', fontSize: 12, marginTop: 5, lineHeight: 18 },
  arrow: { color: '#174C70', fontSize: 27 },
  notice: { backgroundColor: '#E5F2F9', borderRadius: 12, padding: 18, marginTop: 20 },
  noticeTitle: { color: '#174C70', fontSize: 11, fontWeight: '900' },
  noticeText: { color: '#34556C', fontSize: 13, marginTop: 7 },
  footer: { textAlign: 'center', color: '#52677B', fontSize: 11, fontWeight: 'bold', marginTop: 35, letterSpacing: 1 },
  disclaimer: { textAlign: 'center', color: '#8795A3', fontSize: 10, marginTop: 7 },
});
