class VisualLevelMapper:
    def __init__(self):
        self.noise_floor = 0.0015
        self.speech_peak = 0.0200

    def reset(self):
        self.noise_floor = 0.0015
        self.speech_peak = 0.0200

    def map(self, rms: float) -> float:
        rms = max(0.0, float(rms))
        if rms < self.noise_floor * 1.8:
            self.noise_floor = 0.98 * self.noise_floor + 0.02 * rms
        else:
            self.noise_floor = 0.995 * self.noise_floor + 0.005 * min(
                rms, self.noise_floor * 2.5
            )

        signal = max(0.0, rms - self.noise_floor * 1.35)
        if signal <= 0.0008:
            self.speech_peak *= 0.996
            return 0.0

        if signal > self.speech_peak:
            self.speech_peak = 0.70 * self.speech_peak + 0.30 * signal
        else:
            self.speech_peak = max(0.006, self.speech_peak * 0.997)

        normalized = min(1.0, signal / max(self.speech_peak, 0.006))
        return max(0.16, normalized**0.55)
