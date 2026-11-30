import pytest

from nightcut import shorts


def test_caption_backend_uses_libass_when_available(monkeypatch):
    monkeypatch.setattr(shorts, "ffmpeg_filters", lambda: {"scale", "subtitles"})
    assert shorts._caption_backend({"caption_backend": "auto"}) == "subtitles"


def test_caption_backend_uses_portable_fallback_without_libass(monkeypatch):
    monkeypatch.setattr(shorts, "ffmpeg_filters", lambda: {"scale"})
    assert shorts._caption_backend({"caption_backend": "auto"}) == "png_video"


def test_caption_backend_rejects_unknown_value():
    with pytest.raises(ValueError, match="caption_backend"):
        shorts._caption_backend({"caption_backend": "one_png_per_word"})


def _tracks(tmp_path, titles=(("Mix", 2), ("Mic", 1), ("Game", 2), ("Discord", 2), ("Musik", 2))):
    from nightcut.media import AudioStream, MediaInfo
    from nightcut.tracks import timeline_tracks

    streams = [AudioStream(i + 1, i, t, ch, 48000) for i, (t, ch) in enumerate(titles)]
    rec = MediaInfo(tmp_path / "rec.mkv", 600.0, 1920, 1080, 60.0, streams)
    return timeline_tracks(rec, {"mic": streams[1], "game": streams[2], "party": streams[3]}, mix=streams[0])


def test_short_keeps_every_single_track_but_not_the_mix_of_the_recording(tmp_path):
    single = shorts.separate_tracks(_tracks(tmp_path), {})
    assert [t.label for t in single] == ["MIC", "GAME", "PARTY", "Musik"]


def test_short_with_one_track_or_switched_off_stays_a_plain_file(tmp_path):
    audio = _tracks(tmp_path)
    assert shorts.separate_tracks(audio, {"separate_audio": False}) == []
    assert shorts.separate_tracks(audio[:2], {}) == []  # the mix and the mic: nothing to balance
    assert shorts._audio_outputs([]) == ["-map", "[a]"]


def test_short_audio_finished_mix_first_and_default(tmp_path):
    args = shorts._audio_outputs(shorts.separate_tracks(_tracks(tmp_path), {}))
    assert [args[i + 1] for i, a in enumerate(args) if a == "-map"] == ["[a]", "0:2", "0:3", "0:4", "0:5"]
    assert [args[i + 1] for i, a in enumerate(args) if a.startswith("-disposition")] == ["default", "0", "0", "0", "0"]
    assert [a for a in args if a.startswith("title=")] == ["title=MIX", "title=MIC", "title=GAME", "title=PARTY",
                                                           "title=Musik"]


def test_short_timeline_has_single_tracks_on_and_mix_off(tmp_path, monkeypatch):
    import xml.etree.ElementTree as ET

    from nightcut import export_xmeml
    from nightcut.media import AudioStream, MediaInfo

    single = shorts.separate_tracks(_tracks(tmp_path), {})
    in_file = [AudioStream(i + 1, i, f"audio{i}", ch, 48000) for i, ch in enumerate([2, 1, 2, 2, 2])]
    made = lambda p: MediaInfo(p, 42.0, 1080, 1920, 30.0, in_file)  # noqa: E731
    monkeypatch.setattr(shorts, "probe", made)
    monkeypatch.setattr(export_xmeml, "probe", made)
    out = shorts.write_timeline(tmp_path / "short_01.mp4", 1, "Clutch", single, {"export": {"facecam_pip": {}}},
                                "rec Short 01")

    assert out == tmp_path / "short_01.xml"
    seq = ET.parse(out).getroot().find("sequence")
    assert seq.findtext("name") == "rec Short 01"
    assert (seq.findtext("media/video/format/samplecharacteristics/width"),
            seq.findtext("media/video/format/samplecharacteristics/height")) == ("1080", "1920")
    assert seq.findtext("duration") == str(42 * 30)
    a_tracks = seq.findall("media/audio/track")
    assert [t.find("clipitem").findtext("name") for t in a_tracks] == [
        "01 Clutch MIX", "01 Clutch MIC", "01 Clutch GAME", "01 Clutch PARTY", "01 Clutch Musik"]
    assert [t.find("clipitem").findtext("enabled") for t in a_tracks] == ["FALSE", "TRUE", "TRUE", "TRUE", "TRUE"]
    assert [t.find("clipitem").findtext("sourcetrack/trackindex") for t in a_tracks] == ["1", "2", "3", "4", "5"]

def _fake_probe(monkeypatch, channels):
    from nightcut import export_xmeml
    from nightcut.media import AudioStream, MediaInfo

    in_file = [AudioStream(i + 1, i, f"audio{i}", ch, 48000) for i, ch in enumerate(channels)]
    probed = []

    def made(p):
        probed.append(p.name)
        return MediaInfo(p, 42.0, 1080, 1920, 30.0, [] if p.suffix == ".mov" else in_file)
    monkeypatch.setattr(shorts, "probe", made)
    monkeypatch.setattr(export_xmeml, "probe", made)
    return probed


def test_short_timeline_puts_captions_on_their_own_video_track(tmp_path, monkeypatch):
    import xml.etree.ElementTree as ET

    probed = _fake_probe(monkeypatch, [2, 1, 2, 2, 2])
    single = shorts.separate_tracks(_tracks(tmp_path), {})
    short = tmp_path / "short_01.mp4"
    out = shorts.write_timeline(short, 1, "Clutch", single, {"export": {"facecam_pip": {}}}, "rec Short 01",
                                shorts.captions_path(short))

    assert "short_01.mp4" not in probed  # everything comes from the picture without captions
    seq = ET.parse(out).getroot().find("sequence")
    v1, v2 = seq.findall("media/video/track")
    assert v1.findtext("clipitem/file/name") == "short_01_clean.mp4"
    assert v2.findtext("clipitem/file/name") == "short_01_captions.mov"
    assert v2.findtext("clipitem/name") == "01 Clutch (captions)"
    assert v2.findtext("clipitem/alphatype") == "straight"
    assert v2.find("clipitem/filter") is None  # full frame, no move or scale
    assert v2.find("clipitem/file/media/audio") is None
    assert {t.find("clipitem/file").get("id") for t in seq.findall("media/audio/track")} == {"file-short_01_clean"}


def test_short_timeline_with_one_audio_track_keeps_the_mix_on(tmp_path, monkeypatch):
    import xml.etree.ElementTree as ET

    _fake_probe(monkeypatch, [2])
    short = tmp_path / "short_01.mp4"
    out = shorts.write_timeline(short, 1, "Clutch", [], {"export": {"facecam_pip": {}}}, "rec Short 01",
                                shorts.captions_path(short))
    a_tracks = ET.parse(out).getroot().findall("sequence/media/audio/track")
    assert [t.findtext("clipitem/enabled") for t in a_tracks] == ["TRUE"]


def _render_args(tmp_path, monkeypatch, clean):
    from nightcut.media import AudioStream, MediaInfo

    calls = []
    monkeypatch.setattr(shorts, "run", lambda cmd, **kw: calls.append(cmd))
    monkeypatch.setattr(shorts, "ffmpeg_filters", lambda: {"subtitles"})
    monkeypatch.setattr(shorts, "encoder_options", lambda *a, **kw: ["-c:v", "libx264"])
    streams = [AudioStream(i + 1, i, t, 2, 48000) for i, t in enumerate(["Mic", "Game"])]
    info = MediaInfo(tmp_path / "rec.mkv", 600.0, 1920, 1080, 60.0, streams)
    cfg = {"shorts": {"max_s": 59}, "render": {"codec": "libx264"},
           "layout": {"gameplay": {"x": 0, "y": 0, "w": 1, "h": 1}, "facecam": None}}
    single = shorts.separate_tracks(_tracks(tmp_path), {})
    shorts.render(info, {"start": 10.0, "end": 30.0}, 1, {"mic": streams[0], "game": streams[1]},
                  tmp_path / "short_01.ass", cfg, tmp_path, tracks=single, clean=clean)
    return calls[0]


def test_render_writes_the_clean_short_in_the_same_run(tmp_path, monkeypatch):
    cmd = _render_args(tmp_path, monkeypatch, clean=True)
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "split[stack1][clean]" in graph and "asplit[a][a1]" in graph
    outs = [a for a in cmd if a.endswith(".mp4")]
    assert [o.rsplit("\\", 1)[-1].rsplit("/", 1)[-1] for o in outs] == ["short_01.mp4", "short_01_clean.mp4"]
    second = cmd[cmd.index(outs[0]) + 1:]
    maps = [second[i + 1] for i, a in enumerate(second) if a == "-map"]
    assert maps[:2] == ["[clean]", "[a1]"] and len(maps) == 6  # picture, mix, four single tracks


def test_render_without_clean_is_unchanged(tmp_path, monkeypatch):
    cmd = _render_args(tmp_path, monkeypatch, clean=False)
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "split" not in graph and graph.endswith("[a]")
    assert sum(a.endswith(".mp4") for a in cmd) == 1
