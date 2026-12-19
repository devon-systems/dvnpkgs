package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"os"
	"path/filepath"
	"testing"
)

func TestInspectDetectsMarkerAcrossChunkBoundary(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "sample.AppImage")

	// Place URUNTIME_EXTRACT= straddling the 1 MiB read buffer boundary.
	data := make([]byte, 1024*1024+64)
	copy(data[8:], []byte{0x41, 0x49, 0x02})
	copy(data[1024*1024-5:], []byte(uruntimeMarker))
	if err := os.WriteFile(path, data, 0o644); err != nil {
		t.Fatalf("WriteFile failed: %v", err)
	}

	res, err := inspectAppImage(path)
	if err != nil {
		t.Fatalf("inspectAppImage failed: %v", err)
	}
	if !res.isUruntime {
		t.Fatal("expected uruntime marker to be detected across chunk boundary")
	}
	wantSum := sha256.Sum256(data)
	if res.sha256Hex != hex.EncodeToString(wantSum[:]) {
		t.Fatalf("sha256 mismatch: got %s, want %s", res.sha256Hex, hex.EncodeToString(wantSum[:]))
	}
}

func TestInspectNonUruntimeImage(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "classic.AppImage")
	if err := os.WriteFile(path, []byte("ELF\x00classic-appimage"), 0o644); err != nil {
		t.Fatalf("WriteFile failed: %v", err)
	}

	res, err := inspectAppImage(path)
	if err != nil {
		t.Fatalf("inspectAppImage failed: %v", err)
	}
	if res.isUruntime {
		t.Fatal("did not expect uruntime marker in classic image")
	}
}

func TestEnsurePatchedCopyZeroesByte8AndSetsExec(t *testing.T) {
	dir := t.TempDir()
	src := filepath.Join(dir, "src.AppImage")
	dest := filepath.Join(dir, "cache", "abc", "src.AppImage")

	original := []byte("01234567AI\x02payload-URUNTIME_EXTRACT=1")
	if err := os.WriteFile(src, original, 0o640); err != nil {
		t.Fatalf("WriteFile failed: %v", err)
	}

	if err := ensurePatchedCopy(src, dest, 0o640); err != nil {
		t.Fatalf("ensurePatchedCopy failed: %v", err)
	}

	got, err := os.ReadFile(dest)
	if err != nil {
		t.Fatalf("ReadFile failed: %v", err)
	}
	want := append([]byte(nil), original...)
	want[8] = 0
	if !bytes.Equal(got, want) {
		t.Fatalf("patched bytes mismatch: got %x, want %x", got, want)
	}

	info, err := os.Stat(dest)
	if err != nil {
		t.Fatalf("Stat failed: %v", err)
	}
	if info.Mode().Perm() != 0o740 {
		t.Fatalf("expected 0740 mode, got %o", info.Mode().Perm())
	}

	// Ensure no temp files remain.
	entries, err := os.ReadDir(filepath.Dir(dest))
	if err != nil {
		t.Fatalf("ReadDir failed: %v", err)
	}
	if len(entries) != 1 || entries[0].Name() != "src.AppImage" {
		t.Fatalf("unexpected files in cache dir: %v", entries)
	}
}
