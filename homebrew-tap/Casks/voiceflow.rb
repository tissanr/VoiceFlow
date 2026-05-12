cask "voiceflow" do
  version "1.0.0"
  sha256 "PLACEHOLDER_SHA256_UPDATE_AFTER_FIRST_RELEASE"

  url "https://github.com/tissanr/VoiceFlow/releases/download/v#{version}/VoiceFlow-#{version}.zip"
  name "VoiceFlow"
  desc "Local macOS push-to-talk voice-to-text app using on-device AI"
  homepage "https://github.com/tissanr/VoiceFlow"

  depends_on macos: ">= :ventura"
  depends_on arch: :arm64
  depends_on formula: "python@3.12"

  app "VoiceFlow.app"

  postflight do
    venv = "#{appdir}/VoiceFlow.app/Contents/Resources/venv"
    unless File.exist?("#{venv}/bin/python3.12")
      system_command "/opt/homebrew/bin/python3.12",
                     args: ["-m", "venv", venv],
                     print_stderr: false
      system_command "#{venv}/bin/pip",
                     args: [
                       "install",
                       "--quiet",
                       "-r",
                       "#{appdir}/VoiceFlow.app/Contents/Resources/src/requirements.txt",
                     ],
                     print_stderr: false
    end
    # Quarantäne-Flag entfernen (App ist nicht notarisiert)
    system_command "/usr/bin/xattr",
                   args: ["-dr", "com.apple.quarantine", "#{appdir}/VoiceFlow.app"],
                   sudo: false
  end

  uninstall quit: "com.voiceflow.app"

  zap trash: "~/.voiceflow"

  caveats <<~EOS
    Die Python-Umgebung wird beim ersten Install erstellt (~1 GB, dauert einige Minuten).

    Beim ersten Start fragt macOS nach drei Berechtigungen – alle erlauben:
      • Mikrofon
      • Accessibility (Eingabehilfen)
      • Input Monitoring

    Hotkey: Fn + Shift gedrückt halten → sprechen → loslassen
  EOS
end
