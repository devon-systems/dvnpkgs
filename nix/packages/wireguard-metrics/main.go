package main

import (
	"bufio"
	"bytes"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
)

var defaultWGBin = "wg"

var metricPrefixRe = regexp.MustCompile(`^[a-zA-Z_:][a-zA-Z0-9_:]*$`)

type peerSpec struct {
	publicKey string
	name      string
}

type peerFlags []peerSpec

func (p *peerFlags) String() string {
	parts := make([]string, 0, len(*p))
	for _, spec := range *p {
		parts = append(parts, spec.publicKey+"="+spec.name)
	}
	return strings.Join(parts, ",")
}

func (p *peerFlags) Set(value string) error {
	idx := strings.LastIndex(value, "=")
	if idx <= 0 || idx == len(value)-1 {
		return fmt.Errorf("expected PUBKEY=NAME, got %q", value)
	}
	*p = append(*p, peerSpec{
		publicKey: value[:idx],
		name:      value[idx+1:],
	})
	return nil
}

type peerStats struct {
	latestHandshake int64
	receiveBytes    uint64
	transmitBytes   uint64
}

func parseDump(r io.Reader) (map[string]peerStats, error) {
	stats := make(map[string]peerStats)
	scanner := bufio.NewScanner(r)
	lineNo := 0
	for scanner.Scan() {
		lineNo++
		line := scanner.Text()
		if line == "" {
			continue
		}
		fields := strings.Split(line, "\t")
		// Line 1 is the interface record (4 fields); peers have 8 fields.
		if lineNo == 1 && len(fields) == 4 {
			continue
		}
		if len(fields) < 8 {
			return nil, fmt.Errorf("line %d: expected at least 8 tab-separated fields, got %d", lineNo, len(fields))
		}
		handshake, err := strconv.ParseInt(fields[4], 10, 64)
		if err != nil {
			return nil, fmt.Errorf("line %d: invalid handshake timestamp %q: %w", lineNo, fields[4], err)
		}
		rx, err := strconv.ParseUint(fields[5], 10, 64)
		if err != nil {
			return nil, fmt.Errorf("line %d: invalid receive bytes %q: %w", lineNo, fields[5], err)
		}
		tx, err := strconv.ParseUint(fields[6], 10, 64)
		if err != nil {
			return nil, fmt.Errorf("line %d: invalid transmit bytes %q: %w", lineNo, fields[6], err)
		}
		stats[fields[0]] = peerStats{
			latestHandshake: handshake,
			receiveBytes:    rx,
			transmitBytes:   tx,
		}
	}
	if err := scanner.Err(); err != nil {
		return nil, err
	}
	return stats, nil
}

func escapeLabelValue(value string) string {
	r := strings.NewReplacer(`\`, `\\`, "\n", `\n`, `"`, `\"`)
	return r.Replace(value)
}

func formatMetrics(prefix string, peers []peerSpec, stats map[string]peerStats) (string, error) {
	if !metricPrefixRe.MatchString(prefix) {
		return "", fmt.Errorf("invalid metric prefix %q", prefix)
	}
	if len(peers) == 0 {
		return "", errors.New("at least one --peer PUBKEY=NAME is required")
	}

	sorted := append([]peerSpec(nil), peers...)
	sort.Slice(sorted, func(i, j int) bool {
		return sorted[i].name < sorted[j].name
	})

	type resolved struct {
		name  string
		stats peerStats
	}
	entries := make([]resolved, 0, len(sorted))
	for _, spec := range sorted {
		st, ok := stats[spec.publicKey]
		if !ok {
			return "", fmt.Errorf("peer %q (%s) not found in WireGuard dump", spec.name, spec.publicKey)
		}
		entries = append(entries, resolved{name: spec.name, stats: st})
	}

	var b strings.Builder
	fmt.Fprintf(&b, "# HELP %slatest_handshake_timestamp_seconds UNIX timestamp of the latest WireGuard handshake.\n", prefix)
	fmt.Fprintf(&b, "# TYPE %slatest_handshake_timestamp_seconds gauge\n", prefix)
	for _, e := range entries {
		fmt.Fprintf(&b, "%slatest_handshake_timestamp_seconds{peer=\"%s\"} %d\n", prefix, escapeLabelValue(e.name), e.stats.latestHandshake)
	}

	fmt.Fprintf(&b, "# HELP %sreceive_bytes_total Total bytes received from the WireGuard peer.\n", prefix)
	fmt.Fprintf(&b, "# TYPE %sreceive_bytes_total counter\n", prefix)
	for _, e := range entries {
		fmt.Fprintf(&b, "%sreceive_bytes_total{peer=\"%s\"} %d\n", prefix, escapeLabelValue(e.name), e.stats.receiveBytes)
	}

	fmt.Fprintf(&b, "# HELP %stransmit_bytes_total Total bytes transmitted to the WireGuard peer.\n", prefix)
	fmt.Fprintf(&b, "# TYPE %stransmit_bytes_total counter\n", prefix)
	for _, e := range entries {
		fmt.Fprintf(&b, "%stransmit_bytes_total{peer=\"%s\"} %d\n", prefix, escapeLabelValue(e.name), e.stats.transmitBytes)
	}

	return b.String(), nil
}

func writeFileAtomically(outputPath string, content string) error {
	dir := filepath.Dir(outputPath)
	base := filepath.Base(outputPath)
	tmp, err := os.CreateTemp(dir, "."+base+".*")
	if err != nil {
		return err
	}
	tmpName := tmp.Name()
	keep := false
	defer func() {
		if !keep {
			_ = os.Remove(tmpName)
		}
	}()

	if err := tmp.Chmod(0o644); err != nil {
		_ = tmp.Close()
		return err
	}
	if _, err := io.WriteString(tmp, content); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Sync(); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	if err := os.Rename(tmpName, outputPath); err != nil {
		return err
	}
	keep = true
	return nil
}

func run(args []string) error {
	fs := flag.NewFlagSet("wireguard-metrics", flag.ContinueOnError)
	iface := fs.String("interface", "", "WireGuard interface name")
	output := fs.String("output", "", "Destination .prom textfile path")
	prefix := fs.String("prefix", "wireguard_peer_", "Prometheus metric name prefix")
	wgBin := fs.String("wg-bin", defaultWGBin, "Path to the wg binary")
	var peers peerFlags
	fs.Var(&peers, "peer", "Peer mapping in PUBKEY=NAME format (repeatable)")

	if err := fs.Parse(args); err != nil {
		return err
	}
	if *iface == "" {
		return errors.New("--interface is required")
	}
	if *output == "" {
		return errors.New("--output is required")
	}

	cmd := exec.Command(*wgBin, "show", *iface, "dump")
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		msg := strings.TrimSpace(stderr.String())
		if msg != "" {
			return fmt.Errorf("wg show %s dump: %w: %s", *iface, err, msg)
		}
		return fmt.Errorf("wg show %s dump: %w", *iface, err)
	}

	stats, err := parseDump(&stdout)
	if err != nil {
		return err
	}
	rendered, err := formatMetrics(*prefix, peers, stats)
	if err != nil {
		return err
	}
	return writeFileAtomically(*output, rendered)
}

func main() {
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintf(os.Stderr, "wireguard-metrics: %v\n", err)
		os.Exit(1)
	}
}
