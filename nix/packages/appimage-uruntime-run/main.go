package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"syscall"
)

const (
	uruntimeMarker = "URUNTIME_EXTRACT="
	// Linux FICLONE ioctl number (_IOW(0x94, 9, int)).
	ficloneIoctl = 0x40049409
)

var defaultUpstreamAppimageRun = "appimage-run"

type inspectResult struct {
	isUruntime bool
	sha256Hex  string
	mode       os.FileMode
}

// inspectAppImage scans for the uruntime marker and computes SHA-256 in a single sequential pass.
func inspectAppImage(path string) (inspectResult, error) {
	f, err := os.Open(path)
	if err != nil {
		return inspectResult{}, err
	}
	defer f.Close()

	info, err := f.Stat()
	if err != nil {
		return inspectResult{}, err
	}

	marker := []byte(uruntimeMarker)
	overlapLen := len(marker) - 1
	hasher := sha256.New()
	buf := make([]byte, 1024*1024)
	tail := make([]byte, 0, overlapLen)
	found := false

	for {
		n, readErr := f.Read(buf)
		if n > 0 {
			chunk := buf[:n]
			_, _ = hasher.Write(chunk)
			if !found {
				if len(tail) > 0 {
					window := make([]byte, 0, len(tail)+min(len(chunk), len(marker)))
					window = append(window, tail...)
					window = append(window, chunk[:min(len(chunk), len(marker))]...)
					if bytes.Contains(window, marker) {
						found = true
					}
				}
				if !found && bytes.Contains(chunk, marker) {
					found = true
				}
				if !found {
					if len(chunk) >= overlapLen {
						tail = append(tail[:0], chunk[len(chunk)-overlapLen:]...)
					} else {
						combined := append(tail, chunk...)
						if len(combined) > overlapLen {
							combined = combined[len(combined)-overlapLen:]
						}
						tail = append(tail[:0], combined...)
					}
				}
			}
		}
		if errors.Is(readErr, io.EOF) {
			break
		}
		if readErr != nil {
			return inspectResult{}, readErr
		}
	}

	return inspectResult{
		isUruntime: found,
		sha256Hex:  hex.EncodeToString(hasher.Sum(nil)),
		mode:       info.Mode().Perm(),
	}, nil
}

func cacheRoot() (string, error) {
	if xdg := os.Getenv("XDG_CACHE_HOME"); xdg != "" {
		return filepath.Join(xdg, "appimage-run", "uruntime"), nil
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return "", err
	}
	return filepath.Join(home, ".cache", "appimage-run", "uruntime"), nil
}

func isExecutableFile(path string) bool {
	info, err := os.Stat(path)
	if err != nil || info.IsDir() {
		return false
	}
	return info.Mode().Perm()&0o111 != 0
}

func tryReflink(dst, src *os.File) bool {
	_, _, errno := syscall.Syscall(syscall.SYS_IOCTL, dst.Fd(), ficloneIoctl, src.Fd())
	return errno == 0
}

// ensurePatchedCopy creates an atomic patched copy (byte 8 zeroed) in the cache directory.
func ensurePatchedCopy(srcPath, destPath string, srcMode os.FileMode) error {
	if isExecutableFile(destPath) {
		return nil
	}

	destDir := filepath.Dir(destPath)
	if err := os.MkdirAll(destDir, 0o755); err != nil {
		return err
	}

	src, err := os.Open(srcPath)
	if err != nil {
		return err
	}
	defer src.Close()

	tmp, err := os.CreateTemp(destDir, ".uruntime.*")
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

	if !tryReflink(tmp, src) {
		if _, err := src.Seek(0, io.SeekStart); err != nil {
			_ = tmp.Close()
			return err
		}
		if _, err := io.Copy(tmp, src); err != nil {
			_ = tmp.Close()
			return err
		}
	}

	// Clear byte 8 (AppImage type-2 magic) so binfmt_misc does not recurse on re-exec.
	if _, err := tmp.WriteAt([]byte{0}, 8); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Chmod(srcMode | 0o100); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	if err := os.Rename(tmpName, destPath); err != nil {
		return err
	}
	keep = true
	return nil
}

func upstreamPath() string {
	if env := os.Getenv("UPSTREAM_APPIMAGE_RUN"); env != "" {
		return env
	}
	return defaultUpstreamAppimageRun
}

func execBinary(binary string, args []string) error {
	argv := make([]string, 0, len(args)+1)
	argv = append(argv, binary)
	argv = append(argv, args...)
	return syscall.Exec(binary, argv, os.Environ())
}

func run(args []string) error {
	upstream := upstreamPath()
	if len(args) == 0 || strings.HasPrefix(args[0], "-") {
		return execBinary(upstream, args)
	}

	resolved, err := filepath.EvalSymlinks(args[0])
	if err != nil {
		return fmt.Errorf("resolve %s: %w", args[0], err)
	}
	resolved, err = filepath.Abs(resolved)
	if err != nil {
		return fmt.Errorf("abs %s: %w", args[0], err)
	}
	rest := args[1:]

	res, err := inspectAppImage(resolved)
	if err != nil {
		return fmt.Errorf("inspect %s: %w", resolved, err)
	}
	if !res.isUruntime {
		forward := make([]string, 0, len(rest)+1)
		forward = append(forward, resolved)
		forward = append(forward, rest...)
		return execBinary(upstream, forward)
	}

	root, err := cacheRoot()
	if err != nil {
		return fmt.Errorf("resolve cache dir: %w", err)
	}
	dest := filepath.Join(root, res.sha256Hex, filepath.Base(resolved))
	if err := ensurePatchedCopy(resolved, dest, res.mode); err != nil {
		return fmt.Errorf("prepare patched uruntime image: %w", err)
	}
	return execBinary(dest, rest)
}

func main() {
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintf(os.Stderr, "appimage-run: %v\n", err)
		os.Exit(1)
	}
}
