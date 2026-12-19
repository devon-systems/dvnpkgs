package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestParseDumpAndFormatMetrics(t *testing.T) {
	dump := strings.Join([]string{
		"privkey\tlocalpub=\t51820\toff",
		"peerKey1=\t(none)\t1.2.3.4:51820\t10.254.2.2/32\t1700000100\t12345\t67890\t25",
		"peerKey2=\t(none)\t5.6.7.8:51820\t10.254.2.3/32\t1700000200\t111\t222\t25",
	}, "\n") + "\n"

	stats, err := parseDump(strings.NewReader(dump))
	if err != nil {
		t.Fatalf("parseDump failed: %v", err)
	}

	peers := []peerSpec{
		{publicKey: "peerKey2=", name: "olivine"},
		{publicKey: "peerKey1=", name: "goldenrod"},
	}

	rendered, err := formatMetrics("johto_wireguard_peer_", peers, stats)
	if err != nil {
		t.Fatalf("formatMetrics failed: %v", err)
	}

	for _, want := range []string{
		"# TYPE johto_wireguard_peer_latest_handshake_timestamp_seconds gauge",
		`johto_wireguard_peer_latest_handshake_timestamp_seconds{peer="goldenrod"} 1700000100`,
		`johto_wireguard_peer_receive_bytes_total{peer="olivine"} 111`,
		`johto_wireguard_peer_transmit_bytes_total{peer="goldenrod"} 67890`,
	} {
		if !strings.Contains(rendered, want) {
			t.Errorf("missing %q in output:\n%s", want, rendered)
		}
	}
}

func TestFormatMetricsRejectsMissingPeer(t *testing.T) {
	stats := map[string]peerStats{}
	_, err := formatMetrics(
		"johto_wireguard_peer_",
		[]peerSpec{{publicKey: "missing=", name: "olivine"}},
		stats,
	)
	if err == nil {
		t.Fatal("expected error for missing peer")
	}
}

func TestPeerFlagHandlesBase64Padding(t *testing.T) {
	var pf peerFlags
	if err := pf.Set("abc123+/==olivine"); err != nil {
		t.Fatalf("Set failed: %v", err)
	}
	if pf[0].publicKey != "abc123+/=" || pf[0].name != "olivine" {
		t.Fatalf("unexpected parse: %+v", pf[0])
	}
}

func TestWriteFileAtomically(t *testing.T) {
	dir := t.TempDir()
	out := filepath.Join(dir, "wireguard.prom")
	if err := writeFileAtomically(out, "metric 1\n"); err != nil {
		t.Fatalf("writeFileAtomically failed: %v", err)
	}
	info, err := os.Stat(out)
	if err != nil {
		t.Fatalf("Stat failed: %v", err)
	}
	if info.Mode().Perm() != 0o644 {
		t.Fatalf("expected 0644, got %o", info.Mode().Perm())
	}
	data, err := os.ReadFile(out)
	if err != nil {
		t.Fatalf("ReadFile failed: %v", err)
	}
	if string(data) != "metric 1\n" {
		t.Fatalf("unexpected content: %q", string(data))
	}
}
