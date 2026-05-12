from ui.overlay_levels import VisualLevelMapper


def test_visual_level_mapper_keeps_quiet_speech_visible():
    mapper = VisualLevelMapper()

    for _ in range(20):
        assert mapper.map(0.001) == 0.0

    levels = [mapper.map(0.006) for _ in range(10)]

    assert max(levels) >= 0.16


def test_visual_level_mapper_does_not_amplify_steady_noise():
    mapper = VisualLevelMapper()

    levels = [mapper.map(0.0012) for _ in range(60)]

    assert max(levels) == 0.0


def test_visual_level_mapper_recovers_after_loud_then_quiet_speech():
    mapper = VisualLevelMapper()

    for _ in range(20):
        mapper.map(0.04)

    quiet_levels = [mapper.map(0.007) for _ in range(40)]

    assert max(quiet_levels[-10:]) >= 0.16
