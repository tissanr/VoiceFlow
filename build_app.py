#!/usr/bin/env python3
"""
Erstellt VoiceFlow.app in ~/Applications.

Ausführen:  python build_app.py
"""

import os
import subprocess
import tempfile
from pathlib import Path

HOME = Path.home()
VOICEFLOW_DIR = Path(__file__).resolve().parent
APP_DEST = HOME / "Applications" / "VoiceFlow.app"


INFO_PLIST = """\
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key>
    <string>VoiceFlow</string>

    <key>CFBundleIdentifier</key>
    <string>com.voiceflow.app</string>

    <key>CFBundleExecutable</key>
    <string>VoiceFlow</string>

    <key>CFBundleVersion</key>
    <string>1.0</string>

    <key>CFBundleShortVersionString</key>
    <string>1.0</string>

    <key>CFBundlePackageType</key>
    <string>APPL</string>

    <key>LSUIElement</key>
    <true/>

    <key>NSMicrophoneUsageDescription</key>
    <string>VoiceFlow benötigt das Mikrofon für lokale Spracherkennung.</string>

    <key>NSAppleEventsUsageDescription</key>
    <string>VoiceFlow benötigt AppleScript um erkannten Text in andere Apps einzufügen.</string>

    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
</dict>
</plist>
"""

# Nativer arm64 Launcher:
#   - fork() damit VoiceFlow.app als Parent am Leben bleibt
#   - Unix-Socket-Server: Text-Injektion + Mikrofon-Aufnahme
#   - Nur VoiceFlow.app braucht Accessibility- und Mikrofon-Berechtigung
#
# Socket-Protokoll:
#   "TYPE<utf8text>"  → Unicode-Keyboard-Events posten (kein Clipboard), antwortet "ok"
#   "PASTE"           → Cmd+V simulieren, antwortet "ok"
#   "START_RECORDING[:device-name]" → CoreAudio-Aufnahme starten, antwortet "ok"
#   "STOP_RECORDING"  → Aufnahme stoppen, antwortet 4 Bytes (uint32 Samples) + raw int16 PCM
#   "GET_RMS"         → antwortet 4 Bytes (float32 aktueller RMS-Pegel)
LAUNCHER_C = """\
#include <unistd.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <math.h>
#include <sys/wait.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <pthread.h>
#include <fcntl.h>
#include <errno.h>
#include <signal.h>
#include <ApplicationServices/ApplicationServices.h>
#include <CoreFoundation/CoreFoundation.h>
#include <CoreAudio/CoreAudio.h>
#include <AudioToolbox/AudioToolbox.h>
#include <mach-o/dyld.h>

#define SOCKET_PATH    "/tmp/.voiceflow_inject.sock"
#define CMD_BUF        (64 * 1024)  /* 64 KB – reicht für lange Diktat-Texte */
#define SAMPLE_RATE    16000
#define CHANNELS       1
#define NUM_BUFS            3
#define BUF_FRAMES          2048
#define INITIAL_MAX_SAMPLES (SAMPLE_RATE * 120)   /* Start mit 2 min */
#define HARD_MAX_SAMPLES    (SAMPLE_RATE * 1800)  /* 30 min Sicherheitsgrenze */

/* ---- Audio-State ---- */
typedef struct {
    int16_t         *data;
    uint32_t         capacity;
    uint32_t         count;
    int              active;
    AudioQueueRef    queue;
    AudioQueueBufferRef bufs[NUM_BUFS];
    pthread_mutex_t  lock;
} RecordState;

static RecordState g_rec;
static volatile float g_current_rms = 0.0f;

static int acquire_instance_lock(void) {
    char *home = getenv("HOME");
    if (!home) return -1;

    char dir[512], path[512];
    snprintf(dir, sizeof(dir), "%s/.voiceflow", home);
    mkdir(dir, 0755);
    snprintf(path, sizeof(path), "%s/voiceflow.lock", dir);

    int fd = open(path, O_RDWR | O_CREAT, 0644);
    if (fd < 0) return -1;
    if (flock(fd, LOCK_EX | LOCK_NB) != 0) {
        close(fd);
        return -1;
    }

    char pidbuf[32];
    int n = snprintf(pidbuf, sizeof(pidbuf), "%d", getpid());
    ftruncate(fd, 0);
    lseek(fd, 0, SEEK_SET);
    if (n > 0) write(fd, pidbuf, (size_t)n);
    return fd;
}

static int rec_ensure_capacity(RecordState *r, uint32_t needed) {
    if (needed <= r->capacity) return 1;
    uint32_t next = r->capacity ? r->capacity : INITIAL_MAX_SAMPLES;
    while (next < needed && next < HARD_MAX_SAMPLES) {
        uint32_t doubled = next * 2;
        if (doubled <= next) {
            next = HARD_MAX_SAMPLES;
            break;
        }
        next = doubled;
    }
    if (next < needed) return 0;
    int16_t *grown = (int16_t *)realloc(r->data, next * sizeof(int16_t));
    if (!grown) return 0;
    r->data = grown;
    r->capacity = next;
    return 1;
}

static void aq_cb(void *ud, AudioQueueRef aq, AudioQueueBufferRef buf,
                  const AudioTimeStamp *ts, UInt32 npkts,
                  const AudioStreamPacketDescription *pd) {
    RecordState *r = (RecordState *)ud;
    uint32_t n = buf->mAudioDataByteSize / sizeof(int16_t);
    pthread_mutex_lock(&r->lock);
    if (r->active) {
        /* RMS nur aktualisieren wenn aktiv – verhindert stale-Wert nach rec_stop */
        if (n > 0) {
            int16_t *s = (int16_t *)buf->mAudioData;
            float sum = 0.0f;
            for (uint32_t i = 0; i < n; i++) { float v = s[i] / 32768.0f; sum += v * v; }
            g_current_rms = sqrtf(sum / n);
        }
        if (rec_ensure_capacity(r, r->count + n)) {
            memcpy(r->data + r->count, buf->mAudioData, n * sizeof(int16_t));
            r->count += n;
        }
        AudioQueueEnqueueBuffer(aq, buf, 0, NULL);
    }
    pthread_mutex_unlock(&r->lock);
}

static void log_msg(const char *msg);  /* Forward-Deklaration */

static CFStringRef copy_input_device_uid_by_name(const char *preferred_name) {
    if (!preferred_name || preferred_name[0] == '\\0') return NULL;

    CFStringRef target = CFStringCreateWithCString(
        kCFAllocatorDefault,
        preferred_name,
        kCFStringEncodingUTF8
    );
    if (!target) return NULL;

    AudioObjectPropertyAddress devices_addr = {
        kAudioHardwarePropertyDevices,
        kAudioObjectPropertyScopeGlobal,
        kAudioObjectPropertyElementMain
    };
    UInt32 size = 0;
    OSStatus err = AudioObjectGetPropertyDataSize(
        kAudioObjectSystemObject,
        &devices_addr,
        0,
        NULL,
        &size
    );
    if (err != noErr || size == 0) {
        CFRelease(target);
        return NULL;
    }

    AudioDeviceID *devices = (AudioDeviceID *)malloc(size);
    if (!devices) {
        CFRelease(target);
        return NULL;
    }
    err = AudioObjectGetPropertyData(
        kAudioObjectSystemObject,
        &devices_addr,
        0,
        NULL,
        &size,
        devices
    );
    if (err != noErr) {
        free(devices);
        CFRelease(target);
        return NULL;
    }

    CFStringRef matched_uid = NULL;
    UInt32 count = size / sizeof(AudioDeviceID);
    for (UInt32 i = 0; i < count && !matched_uid; i++) {
        UInt32 stream_size = 0;
        AudioObjectPropertyAddress stream_addr = {
            kAudioDevicePropertyStreams,
            kAudioDevicePropertyScopeInput,
            kAudioObjectPropertyElementMain
        };
        if (AudioObjectGetPropertyDataSize(devices[i], &stream_addr, 0, NULL, &stream_size) != noErr ||
            stream_size == 0) {
            continue;
        }

        CFStringRef name = NULL;
        UInt32 name_size = sizeof(name);
        AudioObjectPropertyAddress name_addr = {
            kAudioObjectPropertyName,
            kAudioObjectPropertyScopeGlobal,
            kAudioObjectPropertyElementMain
        };
        if (AudioObjectGetPropertyData(devices[i], &name_addr, 0, NULL, &name_size, &name) != noErr ||
            !name) {
            continue;
        }

        int is_match = (CFStringCompare(name, target, 0) == kCFCompareEqualTo);
        CFRelease(name);
        if (!is_match) continue;

        UInt32 uid_size = sizeof(matched_uid);
        AudioObjectPropertyAddress uid_addr = {
            kAudioDevicePropertyDeviceUID,
            kAudioObjectPropertyScopeGlobal,
            kAudioObjectPropertyElementMain
        };
        if (AudioObjectGetPropertyData(devices[i], &uid_addr, 0, NULL, &uid_size, &matched_uid) != noErr) {
            matched_uid = NULL;
        }
    }

    free(devices);
    CFRelease(target);
    return matched_uid;
}

static int rec_start(const char *preferred_device_name) {
    g_current_rms = 0.0f;  /* sofortiger Reset – Balken starten immer bei 0 */

    /* Zombie-Aufnahme bereinigen falls Client vorher per Timeout abgebrochen hat */
    pthread_mutex_lock(&g_rec.lock);
    if (g_rec.active) {
        g_rec.active = 0;
        AudioQueueRef zombie_q = g_rec.queue;
        g_rec.queue = NULL;
        g_rec.count = 0;
        pthread_mutex_unlock(&g_rec.lock);
        if (zombie_q) {
            AudioQueueStop(zombie_q, true);
            AudioQueueDispose(zombie_q, true);
        }
        log_msg("[AudioRecorder] Zombie-Aufnahme beendet vor Neustart");
    } else {
        pthread_mutex_unlock(&g_rec.lock);
    }

    pthread_mutex_lock(&g_rec.lock);
    g_rec.count  = 0;
    g_rec.active = 1;
    pthread_mutex_unlock(&g_rec.lock);

    AudioStreamBasicDescription fmt;
    memset(&fmt, 0, sizeof(fmt));
    fmt.mSampleRate       = SAMPLE_RATE;
    fmt.mFormatID         = kAudioFormatLinearPCM;
    fmt.mFormatFlags      = kLinearPCMFormatFlagIsSignedInteger | kLinearPCMFormatFlagIsPacked;
    fmt.mBytesPerPacket   = sizeof(int16_t);
    fmt.mFramesPerPacket  = 1;
    fmt.mBytesPerFrame    = sizeof(int16_t);
    fmt.mChannelsPerFrame = CHANNELS;
    fmt.mBitsPerChannel   = 16;

    OSStatus err = AudioQueueNewInput(&fmt, aq_cb, &g_rec, NULL, NULL, 0, &g_rec.queue);
    if (err != noErr) {
        log_msg("[AudioRecorder] AudioQueueNewInput fehlgeschlagen");
        pthread_mutex_lock(&g_rec.lock);
        g_rec.active = 0;
        pthread_mutex_unlock(&g_rec.lock);
        return 0;
    }
    CFStringRef device_uid = copy_input_device_uid_by_name(preferred_device_name);
    if (device_uid) {
        err = AudioQueueSetProperty(
            g_rec.queue,
            kAudioQueueProperty_CurrentDevice,
            &device_uid,
            sizeof(device_uid)
        );
        if (err == noErr) {
            log_msg("[AudioRecorder] CoreAudio-Gerät gesetzt");
        } else {
            log_msg("[AudioRecorder] CoreAudio-Gerät konnte nicht gesetzt werden");
        }
        CFRelease(device_uid);
    } else if (preferred_device_name && preferred_device_name[0] != '\\0') {
        log_msg("[AudioRecorder] Gewähltes CoreAudio-Gerät nicht gefunden, nutze System-Standard");
    }
    for (int i = 0; i < NUM_BUFS; i++) {
        err = AudioQueueAllocateBuffer(g_rec.queue, BUF_FRAMES * sizeof(int16_t), &g_rec.bufs[i]);
        if (err != noErr) {
            log_msg("[AudioRecorder] AudioQueueAllocateBuffer fehlgeschlagen");
            AudioQueueDispose(g_rec.queue, true);
            g_rec.queue = NULL;
            pthread_mutex_lock(&g_rec.lock);
            g_rec.active = 0;
            pthread_mutex_unlock(&g_rec.lock);
            return 0;
        }
        err = AudioQueueEnqueueBuffer(g_rec.queue, g_rec.bufs[i], 0, NULL);
        if (err != noErr) {
            log_msg("[AudioRecorder] AudioQueueEnqueueBuffer fehlgeschlagen");
            AudioQueueDispose(g_rec.queue, true);
            g_rec.queue = NULL;
            pthread_mutex_lock(&g_rec.lock);
            g_rec.active = 0;
            pthread_mutex_unlock(&g_rec.lock);
            return 0;
        }
    }
    err = AudioQueueStart(g_rec.queue, NULL);
    if (err != noErr) {
        log_msg("[AudioRecorder] AudioQueueStart fehlgeschlagen");
        AudioQueueDispose(g_rec.queue, true);
        g_rec.queue = NULL;
        pthread_mutex_lock(&g_rec.lock);
        g_rec.active = 0;
        pthread_mutex_unlock(&g_rec.lock);
        return 0;
    }
    return 1;
}

static uint32_t rec_stop(void) {
    pthread_mutex_lock(&g_rec.lock);
    g_rec.active = 0;
    AudioQueueRef q = g_rec.queue;
    g_rec.queue = NULL;
    uint32_t n = g_rec.count;
    pthread_mutex_unlock(&g_rec.lock);
    if (q) {
        AudioQueueStop(q, true);
        AudioQueueDispose(q, true);
        g_current_rms = 0.0f;  /* sauberer Zustand nach Aufnahmestopp */
    }
    return n;
}

/* ---- Text-Injektion ---- */
static void inject_cmdv(void) {
    CGEventRef down = CGEventCreateKeyboardEvent(NULL, (CGKeyCode)9, true);
    CGEventSetFlags(down, kCGEventFlagMaskCommand);
    CGEventPost(kCGSessionEventTap, down);
    CFRelease(down);
    usleep(60000);
    CGEventRef up = CGEventCreateKeyboardEvent(NULL, (CGKeyCode)9, false);
    CGEventSetFlags(up, 0);
    CGEventPost(kCGSessionEventTap, up);
    CFRelease(up);
}

/* Injiziert UTF-8-Text direkt als Unicode-Keyboard-Events – kein Clipboard-Zugriff. */
static void inject_type_utf8(const char *utf8, uint32_t len) {
    if (len == 0) return;
    CFStringRef str = CFStringCreateWithBytes(
        kCFAllocatorDefault,
        (const UInt8 *)utf8, (CFIndex)len,
        kCFStringEncodingUTF8, false
    );
    if (!str) return;
    CFIndex n = CFStringGetLength(str);
    for (CFIndex i = 0; i < n; i++) {
        UniChar ch = CFStringGetCharacterAtIndex(str, i);
        if (ch == '\\n') {
            /* Return-Taste: keycode 36 */
            CGEventRef dn = CGEventCreateKeyboardEvent(NULL, 36, true);
            CGEventPost(kCGSessionEventTap, dn);
            CFRelease(dn);
            CGEventRef up = CGEventCreateKeyboardEvent(NULL, 36, false);
            CGEventPost(kCGSessionEventTap, up);
            CFRelease(up);
        } else {
            CGEventRef dn = CGEventCreateKeyboardEvent(NULL, 0, true);
            CGEventKeyboardSetUnicodeString(dn, 1, &ch);
            CGEventPost(kCGSessionEventTap, dn);
            CFRelease(dn);
            CGEventRef up = CGEventCreateKeyboardEvent(NULL, 0, false);
            CGEventKeyboardSetUnicodeString(up, 1, &ch);
            CGEventPost(kCGSessionEventTap, up);
            CFRelease(up);
        }
    }
    CFRelease(str);
}

/* ---- Hilfsfunktionen ---- */
static void log_msg(const char *msg) {
    char *home = getenv("HOME");
    if (!home) return;
    char path[512];
    snprintf(path, sizeof(path), "%s/.voiceflow/voiceflow.log", home);
    FILE *f = fopen(path, "a");
    if (f) { fputs(msg, f); fputc('\\n', f); fclose(f); }
}

static int send_all(int fd, const void *buf, uint32_t len) {
    const char *p = (const char *)buf;
    while (len > 0) {
        ssize_t n = send(fd, p, len, 0);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (n == 0) return -1;
        p += n; len -= (uint32_t)n;
    }
    return 0;
}

static int send_reply(int fd, const void *buf, uint32_t len, const char *context) {
    if (send_all(fd, buf, len) == 0) return 1;
    char msg[256];
    snprintf(msg, sizeof(msg), "[Socket] Antwort fehlgeschlagen (%s): errno=%d", context, errno);
    log_msg(msg);
    return 0;
}

/* ---- Socket-Server ---- */
static void *socket_server(void *arg) {
    int srv = socket(AF_UNIX, SOCK_STREAM, 0);
    if (srv < 0) return NULL;

    unlink(SOCKET_PATH);
    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;
    strncpy(addr.sun_path, SOCKET_PATH, sizeof(addr.sun_path) - 1);

    if (bind(srv, (struct sockaddr*)&addr, sizeof(addr)) < 0) { close(srv); return NULL; }
    if (listen(srv, 5) < 0) { close(srv); return NULL; }

    char *buf = (char *)malloc(CMD_BUF);
    if (!buf) return NULL;

    while (1) {
        int cl = accept(srv, NULL, NULL);
        if (cl < 0) continue;

        /* Lese bis EOF (Python sendet shutdown(SHUT_WR) nach dem Senden). */
        ssize_t total = 0;
        while (total < CMD_BUF - 1) {
            ssize_t n = recv(cl, buf + total, CMD_BUF - 1 - total, 0);
            if (n <= 0) break;
            total += n;
        }

        if (total > 0) {
            buf[total] = '\\0';
            if (strncmp(buf, "TYPE", 4) == 0) {
                /* buf+4 enthält den UTF-8-Text; Länge = total - 4 */
                inject_type_utf8(buf + 4, (uint32_t)(total - 4));
                send_reply(cl, "ok", 2, "TYPE");
            } else if (strncmp(buf, "START_RECORDING", 15) == 0) {
                const char *device_name = "";
                if (total > 16 && buf[15] == ':') {
                    device_name = buf + 16;
                }
                if (rec_start(device_name)) {
                    send_reply(cl, "ok", 2, "START_RECORDING");
                } else {
                    send_reply(cl, "fail", 4, "START_RECORDING");
                }
            } else if (strncmp(buf, "STOP_RECORDING", 14) == 0) {
                uint32_t cnt = rec_stop();
                if (send_reply(cl, &cnt, 4, "STOP_RECORDING/header") && cnt > 0) {
                    send_reply(cl, g_rec.data, cnt * sizeof(int16_t), "STOP_RECORDING/audio");
                }
            } else if (strncmp(buf, "GET_RMS", 7) == 0) {
                float rms = g_current_rms;
                send_reply(cl, &rms, sizeof(rms), "GET_RMS");
            } else if (strncmp(buf, "PASTE", 5) == 0) {
                inject_cmdv();
                send_reply(cl, "ok", 2, "PASTE");
            }
        }
        close(cl);
    }
    free(buf);
    return NULL;
}

int main(void) {
    signal(SIGPIPE, SIG_IGN);

    int lock_fd = acquire_instance_lock();
    if (lock_fd < 0) {
        log_msg("[VoiceFlow] Bereits laufende Instanz gefunden → Launcher beendet sich vor Socket-Start");
        return 0;
    }

    g_rec.data     = (int16_t *)malloc(INITIAL_MAX_SAMPLES * sizeof(int16_t));
    g_rec.capacity = g_rec.data ? INITIAL_MAX_SAMPLES : 0;
    pthread_mutex_init(&g_rec.lock, NULL);

    /* ##PATH_DECL## */

    pthread_t thread;
    pthread_create(&thread, NULL, socket_server, NULL);
    pthread_detach(thread);
    usleep(100000);

    pid_t pid = fork();
    if (pid == 0) {
        setenv("VOICEFLOW_LOCK_HELD_BY_LAUNCHER", "1", 1);
        char *argv[] = {(char *)python, "-u", (char *)script, NULL};
        execv(python, argv);
        _exit(1);
    }
    int status;
    waitpid(pid, &status, 0);
    unlink(SOCKET_PATH);
    free(g_rec.data);
    close(lock_fd);
    return 0;
}
"""


_BUNDLE_PATH_DECL = """\
    char _py_buf[4096], _sc_buf[4096];
    {
        char _exe[4096]; uint32_t _len = (uint32_t)sizeof(_exe);
        _NSGetExecutablePath(_exe, &_len);
        char *_s = strrchr(_exe, '/'); if (_s) *_s = '\\0';
        _s = strrchr(_exe, '/'); if (_s) *_s = '\\0';
        snprintf(_py_buf, sizeof(_py_buf), "%s/Resources/venv/bin/python3.12", _exe);
        snprintf(_sc_buf, sizeof(_sc_buf), "%s/Resources/src/main.py", _exe);
    }
    const char *python = _py_buf;
    const char *script = _sc_buf;\
"""

# Source files to copy into bundle (excludes venv, __pycache__, tests, build artefacts)
_BUNDLE_DIRS = ["core", "ui", "settings", "tools", "resources"]
_BUNDLE_FILES = ["main.py", "requirements.txt"]


def build(
    python_path: "Optional[Path]" = None,
    script_path: "Optional[Path]" = None,
    dest: "Optional[Path]" = None,
    bundle: bool = False,
) -> None:
    import shutil

    print("🔨 Baue VoiceFlow.app …")

    app_dest = dest if dest else APP_DEST
    macos_dir = app_dest / "Contents" / "MacOS"
    resources_dir = app_dest / "Contents" / "Resources"
    macos_dir.mkdir(parents=True, exist_ok=True)
    resources_dir.mkdir(parents=True, exist_ok=True)

    # Info.plist
    (app_dest / "Contents" / "Info.plist").write_text(INFO_PLIST)
    print("   ✅ Info.plist geschrieben")

    # App-Icon kopieren
    icon_src = VOICEFLOW_DIR / "resources" / "VoiceFlow.icns"
    if icon_src.exists():
        shutil.copy2(icon_src, resources_dir / "AppIcon.icns")
        print("   ✅ App-Icon kopiert")

    # C-Launcher kompilieren
    if bundle:
        launcher_c = LAUNCHER_C.replace("/* ##PATH_DECL## */", _BUNDLE_PATH_DECL)
    else:
        py = python_path or (VOICEFLOW_DIR / "venv" / "bin" / "python3.12")
        sc = script_path or (VOICEFLOW_DIR / "main.py")
        launcher_c = LAUNCHER_C.replace(
            "/* ##PATH_DECL## */",
            f'    const char *python = "{py}";\n    const char *script = "{sc}";',
        )
    with tempfile.NamedTemporaryFile(suffix=".c", delete=False, mode="w") as f:
        f.write(launcher_c)
        c_src = f.name

    launcher = macos_dir / "VoiceFlow"
    result = subprocess.run(
        [
            "cc",
            "-arch",
            "arm64",
            "-framework",
            "ApplicationServices",
            "-framework",
            "CoreFoundation",
            "-framework",
            "CoreAudio",
            "-framework",
            "AudioToolbox",
            "-o",
            str(launcher),
            c_src,
        ],
        capture_output=True,
        text=True,
    )
    os.unlink(c_src)

    if result.returncode != 0:
        print(f"   ❌ Compiler-Fehler: {result.stderr}")
        return

    print("   ✅ arm64 Launcher kompiliert")

    # Bundle-Modus: Python-Quellcode ins Bundle kopieren
    if bundle:
        src_dir = resources_dir / "src"
        if src_dir.exists():
            shutil.rmtree(src_dir)
        src_dir.mkdir()
        for d in _BUNDLE_DIRS:
            s = VOICEFLOW_DIR / d
            if s.exists():
                shutil.copytree(
                    s,
                    src_dir / d,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                )
        for fname in _BUNDLE_FILES:
            s = VOICEFLOW_DIR / fname
            if s.exists():
                shutil.copy2(s, src_dir / fname)
        print("   ✅ Quellcode ins Bundle kopiert")

    # Ad-hoc Code-Signing (damit macOS die Statusbar erlaubt)
    result = subprocess.run(
        ["codesign", "--sign", "-", "--force", str(app_dest)],
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        print("   ✅ App signiert (ad-hoc)")
    else:
        print(f"   ⚠️  Signierung fehlgeschlagen: {result.stderr}")

    print()
    print(f"✅ Fertig!  →  {app_dest}")
    print()
    if not bundle:
        print("Starten: Finder → Home → Applications → VoiceFlow.app")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="VoiceFlow.app bauen")
    parser.add_argument("--python", metavar="PATH", help="Pfad zum Python-Interpreter")
    parser.add_argument("--script", metavar="PATH", help="Pfad zu main.py")
    parser.add_argument("--dest", metavar="PATH", help="Ziel-Pfad für .app-Bundle")
    parser.add_argument(
        "--bundle",
        action="store_true",
        help="Bundle-Modus: Quellcode einbetten, Pfade zur Laufzeit auflösen",
    )
    args = parser.parse_args()
    build(
        python_path=Path(args.python) if args.python else None,
        script_path=Path(args.script) if args.script else None,
        dest=Path(args.dest) if args.dest else None,
        bundle=args.bundle,
    )
