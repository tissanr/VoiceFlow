# Formula für Build-from-Source-Installation.
# Primär für Entwickler oder Nutzer ohne binäres Release.
#
# Usage:
#   brew tap tissanr/voiceflow
#   brew install tissanr/voiceflow/voiceflow
class Voiceflow < Formula
  desc "Local macOS push-to-talk voice-to-text app using on-device AI"
  homepage "https://github.com/tissanr/VoiceFlow"
  license "MIT"

  # Für stabile Releases:
  # url "https://github.com/tissanr/VoiceFlow/archive/refs/tags/v1.0.0.tar.gz"
  # sha256 "PLACEHOLDER_SHA256_UPDATE_AFTER_FIRST_RELEASE"

  # HEAD install (bis zum ersten Tag):
  head "https://github.com/tissanr/VoiceFlow.git", branch: "main"

  bottle :unneeded

  depends_on macos: ">= :ventura"
  depends_on arch: :arm64
  depends_on "python@3.12"

  def install
    # Virtuelle Umgebung anlegen
    system "python3.12", "-m", "venv", libexec/"venv"

    # Python-Abhängigkeiten installieren
    system libexec/"venv/bin/pip", "install", "--quiet", "-r", "requirements.txt"

    # Quellcode nach libexec kopieren
    %w[core ui settings tools resources main.py requirements.txt].each do |entry|
      (libexec/"src").mkpath
      src = Pathname.new(entry)
      next unless src.exist?

      if src.directory?
        (libexec/"src"/entry).mkpath
        system "cp", "-r", entry, libexec/"src"/entry
      else
        cp entry, libexec/"src"/entry
      end
    end

    # .app bauen – Pfade zeigen auf libexec
    system libexec/"venv/bin/python3.12", "build_app.py",
           "--python", libexec/"venv/bin/python3.12",
           "--script", libexec/"src/main.py",
           "--dest", prefix/"VoiceFlow.app"
  end

  def post_install
    # .app in ~/Applications verlinken
    user_apps = Pathname.new(Dir.home)/"Applications"
    user_apps.mkpath
    link = user_apps/"VoiceFlow.app"
    link.unlink if link.exist? || link.symlink?
    link.make_symlink opt_prefix/"VoiceFlow.app"
  end

  def caveats
    <<~EOS
      VoiceFlow.app wurde nach ~/Applications verlinkt.

      Beim ersten Start fragt macOS nach drei Berechtigungen – alle erlauben:
        • Mikrofon
        • Accessibility (Eingabehilfen)
        • Input Monitoring

      Hotkey: Fn + Shift gedrückt halten → sprechen → loslassen
    EOS
  end

  test do
    system libexec/"venv/bin/python3.12", "-c", "import rumps; import mlx; print('ok')"
  end
end
