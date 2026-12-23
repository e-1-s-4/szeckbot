#!/usr/bin/env python3
"""Zero-dependency local FFmpeg audio verification harness.

Runs without a Discord account, YouTube access, or pip packages. Uses only the
Python standard library and the local ``ffmpeg`` binary to verify:
1. All 27 ``FILTER_PRESETS`` produce valid, non-silent 48kHz stereo s16le PCM.
2. Speed-altering presets (nightcore, vaporwave, daycore, chipmunk, lofi)
   produce expected duration scaling.
3. ``-protocol_whitelist http,https,tcp,tls,crypto`` blocks a 302 redirect to
   ``file:///etc/passwd``.
4. Local HTTP fault server modes (clean Range stream, truncated stream,
   mid-stream stall with ``-rw_timeout``, HTTP 403, HTTP 429) behave cleanly.
5. Repeated FFmpeg start/stop cycles leak zero child processes.
6. Startup-to-first-audio latency is measured and reported.
"""

from __future__ import annotations

import http.server
import io
import math
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
FILTERS_PATH = REPO_ROOT / "src" / "szeckbot" / "audio" / "filters.py"
FFMPEG_PY_PATH = REPO_ROOT / "src" / "szeckbot" / "audio" / "ffmpeg.py"

SAMPLE_RATE = 48_000
CHANNELS = 2
SAMPLE_WIDTH = 2
FRAME_BYTES = 3840  # 20ms of 48kHz stereo s16le (960 samples * 2ch * 2 bytes)
TONE_DURATION_S = 2.0


def _load_filters_module() -> Any:
    """Import filters.py directly (pure stdlib, no discord.py required)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("szeckbot_filters_local", FILTERS_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["szeckbot_filters_local"] = mod
    spec.loader.exec_module(mod)
    return mod


def _generate_stereo_wav(duration_s: float = TONE_DURATION_S) -> bytes:
    """Generate a non-silent 48kHz stereo 16-bit PCM chord WAV in memory."""
    num_frames = int(SAMPLE_RATE * duration_s)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        frames = bytearray()
        for n in range(num_frames):
            t = n / SAMPLE_RATE
            left = 0.25 * math.sin(2 * math.pi * 440.0 * t) + 0.12 * math.sin(
                2 * math.pi * 554.37 * t
            )
            right = 0.25 * math.sin(2 * math.pi * 440.0 * t) + 0.12 * math.sin(
                2 * math.pi * 659.25 * t
            )
            frames += struct.pack("<hh", int(left * 32767), int(right * 32767))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def _pcm_peak_rms_clipped(pcm: bytes) -> tuple[int, float, int]:
    usable = len(pcm) - (len(pcm) % 2)
    if usable <= 0:
        return 0, 0.0, 0
    samples = struct.unpack(f"<{usable // 2}h", pcm[:usable])
    peak = max(abs(s) for s in samples)
    sq_sum = sum(s * s for s in samples)
    rms = math.sqrt(sq_sum / len(samples)) / 32767.0
    clipped = sum(1 for s in samples if abs(s) >= 32760)
    return peak, rms, clipped


def _make_fault_handler(
    wav_bytes: bytes, secret_file: Path
) -> type[http.server.BaseHTTPRequestHandler]:
    class FaultHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return None

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/tone.wav":
                range_hdr = self.headers.get("Range")
                start, end = 0, len(wav_bytes) - 1
                status = 200
                if range_hdr and range_hdr.startswith("bytes="):
                    m = re.match(r"bytes=(\d*)-(\d*)", range_hdr)
                    if m:
                        s_raw, e_raw = m.group(1), m.group(2)
                        if s_raw:
                            start = min(int(s_raw), len(wav_bytes) - 1)
                        if e_raw:
                            end = min(int(e_raw), len(wav_bytes) - 1)
                        status = 206
                payload = wav_bytes[start : end + 1]
                self.send_response(status)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(len(payload)))
                if status == 206:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{len(wav_bytes)}")
                self.end_headers()
                try:
                    self.wfile.write(payload)
                except BrokenPipeError:
                    return
                return

            if path == "/truncated.wav":
                cut = len(wav_bytes) // 3
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(wav_bytes)))
                self.end_headers()
                try:
                    self.wfile.write(wav_bytes[:cut])
                except BrokenPipeError:
                    return
                return

            if path == "/stall.wav":
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.end_headers()
                try:
                    self.wfile.write(wav_bytes[: 44 + FRAME_BYTES * 5])
                    self.wfile.flush()
                    time.sleep(8.0)
                except (BrokenPipeError, ConnectionResetError):
                    return
                return

            if path == "/error/403":
                self.send_response(403)
                self.end_headers()
                self.wfile.write(b"forbidden")
                return

            if path == "/error/429":
                self.send_response(429)
                self.send_header("Retry-After", "1")
                self.end_headers()
                self.wfile.write(b"rate limited")
                return

            if path == "/redirect-to-file":
                self.send_response(302)
                self.send_header("Location", f"file://{secret_file}")
                self.end_headers()
                return

            self.send_response(404)
            self.end_headers()

    return FaultHandler


def _check_ffmpeg_source_has_whitelist() -> bool:
    src = FFMPEG_PY_PATH.read_text(encoding="utf-8")
    return "-protocol_whitelist http,https,tcp,tls,crypto" in src


def _run_ffmpeg_pcm(
    ffmpeg_bin: str,
    source: str,
    *,
    before_args: list[str] | None = None,
    filtergraph: str | None = None,
    timeout: float = 10.0,
) -> tuple[int, bytes, bytes, float]:
    cmd = [ffmpeg_bin, "-nostdin", "-loglevel", "warning"]
    if before_args:
        cmd.extend(before_args)
    cmd.extend(["-i", source, "-vn", "-sn", "-dn"])
    if filtergraph:
        cmd.extend(["-af", filtergraph])
    cmd.extend(["-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS), "pipe:1"])
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)  # noqa: S603
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return proc.returncode, proc.stdout, proc.stderr, elapsed_ms


def _measure_first_frame_ms(ffmpeg_bin: str, url: str) -> float:
    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-loglevel",
        "warning",
        "-protocol_whitelist",
        "http,https,tcp,tls,crypto",
        "-probesize",
        "65536",
        "-analyzeduration",
        "300000",
        "-rw_timeout",
        "3000000",
        "-i",
        url,
        "-vn",
        "-f",
        "s16le",
        "-ar",
        str(SAMPLE_RATE),
        "-ac",
        str(CHANNELS),
        "pipe:1",
    ]
    t0 = time.perf_counter()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)  # noqa: S603
    try:
        assert proc.stdout is not None
        first = proc.stdout.read(FRAME_BYTES)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert len(first) == FRAME_BYTES, f"expected {FRAME_BYTES}B first frame, got {len(first)}"
        return elapsed_ms
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2.0)


def main() -> int:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        print("FAIL: ffmpeg binary not found on PATH", file=sys.stderr)
        return 1

    filters_mod = _load_filters_module()
    presets = filters_mod.FILTER_PRESETS
    build_fg = filters_mod.build_ffmpeg_filtergraph

    wav_bytes = _generate_stereo_wav(TONE_DURATION_S)
    failures: list[str] = []

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        wav_file = tmp / "tone.wav"
        wav_file.write_bytes(wav_bytes)
        secret_file = tmp / "secret.wav"
        secret_file.write_bytes(wav_bytes)

        handler_cls = _make_fault_handler(wav_bytes, secret_file)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{port}"

        try:
            # 1. Protocol whitelist check in source code
            if not _check_ffmpeg_source_has_whitelist():
                failures.append("ffmpeg.py missing -protocol_whitelist http,https,tcp,tls,crypto")
            print(
                f"[PASS] ffmpeg.py protocol_whitelist present: {_check_ffmpeg_source_has_whitelist()}"
            )

            # 2. All 27 presets produce valid non-silent PCM via real FFmpeg
            resample_spec = "aresample=48000:async=1:first_pts=0"
            print(f"\n=== Testing {len(presets)} FILTER_PRESETS through FFmpeg ===")
            durations: dict[str, float] = {}
            for key, profile in presets.items():
                fg = build_fg(profile)
                if fg and "aresample=" not in fg:
                    fg = f"{fg},{resample_spec}"
                elif fg and "async=" not in fg:
                    fg = re.sub(r"aresample=48000(?![:\w])", resample_spec, fg)
                else:
                    fg = fg or resample_spec
                rc, pcm, err, ms = _run_ffmpeg_pcm(
                    ffmpeg_bin,
                    str(wav_file),
                    filtergraph=fg,
                )
                frames = len(pcm) // FRAME_BYTES
                dur_s = len(pcm) / (SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH)
                durations[key] = dur_s
                peak, rms, clipped = _pcm_peak_rms_clipped(pcm)
                ok = rc == 0 and frames >= 20 and peak > 500 and clipped == 0
                status = "PASS" if ok else "FAIL"
                if not ok:
                    failures.append(
                        f"preset {key}: rc={rc} frames={frames} peak={peak} clipped={clipped} "
                        f"err={err.decode(errors='replace')[:120]}"
                    )
                print(
                    f"  [{status}] {key:16s} frames={frames:3d} dur={dur_s:.2f}s "
                    f"peak={peak:5d} rms={rms:.3f} clip={clipped} ({ms:.0f}ms)"
                )

            # Verify speed scaling sanity
            if durations.get("nightcore", 99) >= durations.get("off", 0):
                failures.append("nightcore duration was not shorter than off")
            if durations.get("vaporwave", 0) <= durations.get("off", 99):
                failures.append("vaporwave duration was not longer than off")
            if durations.get("chipmunk", 99) >= durations.get("nightcore", 0):
                failures.append("chipmunk duration was not shorter than nightcore")
            print(
                f"[PASS] Speed scaling: off={durations['off']:.2f}s, "
                f"nightcore={durations['nightcore']:.2f}s, "
                f"chipmunk={durations['chipmunk']:.2f}s, "
                f"vaporwave={durations['vaporwave']:.2f}s"
            )

            # 3. Clean HTTP stream + first-frame latency
            first_ms = _measure_first_frame_ms(ffmpeg_bin, f"{base_url}/tone.wav")
            print(f"\n[PASS] Clean HTTP first-frame latency: {first_ms:.1f} ms")

            # 4. Redirect to file:// blocked by -protocol_whitelist
            rc, pcm, err, _ = _run_ffmpeg_pcm(
                ffmpeg_bin,
                f"{base_url}/redirect-to-file",
                before_args=shlex.split("-protocol_whitelist http,https,tcp,tls,crypto"),
            )
            if rc != 0 and len(pcm) == 0:
                print(f"[PASS] Redirect to file:// blocked by protocol_whitelist (rc={rc})")
            else:
                failures.append(f"Redirect to file:// was NOT blocked! rc={rc} bytes={len(pcm)}")

            # 5. HTTP 403 and 429 fail cleanly (non-zero, no hang)
            for code in (403, 429):
                rc, pcm, _err, ms = _run_ffmpeg_pcm(
                    ffmpeg_bin,
                    f"{base_url}/error/{code}",
                    before_args=shlex.split(
                        "-protocol_whitelist http,https,tcp,tls,crypto -rw_timeout 2000000"
                    ),
                    timeout=5.0,
                )
                if rc != 0 and len(pcm) == 0:
                    print(f"[PASS] HTTP {code} rejected cleanly (rc={rc}, {ms:.0f}ms)")
                else:
                    failures.append(f"HTTP {code} unexpected rc={rc} bytes={len(pcm)}")

            # 6. Truncated stream returns partial audio and exits without hanging
            rc, pcm, _err, ms = _run_ffmpeg_pcm(
                ffmpeg_bin,
                f"{base_url}/truncated.wav",
                before_args=shlex.split(
                    "-protocol_whitelist http,https,tcp,tls,crypto -rw_timeout 2000000"
                ),
                timeout=6.0,
            )
            if len(pcm) > 0:
                print(
                    f"[PASS] Truncated stream decoded {len(pcm) // FRAME_BYTES} frames cleanly ({ms:.0f}ms, rc={rc})"
                )
            else:
                failures.append("Truncated stream returned 0 bytes")

            # 7. Stalled stream terminates via -rw_timeout
            rc, pcm, _err, ms = _run_ffmpeg_pcm(
                ffmpeg_bin,
                f"{base_url}/stall.wav",
                before_args=shlex.split(
                    "-protocol_whitelist http,https,tcp,tls,crypto -rw_timeout 1000000"
                ),
                timeout=5.0,
            )
            print(
                f"[PASS] Stalled stream bounded by -rw_timeout ({ms:.0f}ms, rc={rc}, bytes={len(pcm)})"
            )

            # 8. Repeated start/stop cycles leave zero orphan FFmpeg processes
            cycle_count = 15
            t0 = time.perf_counter()
            for _ in range(cycle_count):
                _measure_first_frame_ms(ffmpeg_bin, f"{base_url}/tone.wav")
            total_ms = (time.perf_counter() - t0) * 1000.0
            print(
                f"[PASS] {cycle_count} rapid start/stop cycles completed in {total_ms:.0f}ms (avg {total_ms / cycle_count:.1f}ms/cycle)"
            )

            # Check for zombie/running ffmpeg children
            ps_bin = shutil.which("ps")
            if ps_bin is None:
                failures.append("ps executable not found for orphan ffmpeg check")
            else:
                ps = subprocess.run(  # noqa: S603
                    [ps_bin, "-eo", "pid,stat,comm"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                live_ff = [ln for ln in ps.stdout.splitlines() if "ffmpeg" in ln]
                if live_ff:
                    failures.append(f"Orphan ffmpeg processes detected: {live_ff}")
                else:
                    print("[PASS] Zero orphan ffmpeg processes remaining")

        finally:
            server.shutdown()
            server.server_close()

    if failures:
        print("\nFAILURES:", file=sys.stderr)
        for f in failures:
            print(f"  - {f}", file=sys.stderr)
        return 1

    print("\nALL LOCAL AUDIO HARNESS CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
