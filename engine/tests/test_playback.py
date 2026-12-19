import threading

from src.playback import Speaker


def test_wait_covers_the_entire_line_including_the_first_enqueue():
    speaker = Speaker(player=lambda image: True)
    try:
        speaker.begin()
        assert not speaker.wait(0)
        speaker.finish()
        assert speaker.wait(2)
    finally:
        speaker.close()


def test_next_line_keeps_pending_audio_and_subtitles():
    started = threading.Event()
    release = threading.Event()
    played, states = [], []

    def player(image):
        played.append(image)
        started.set()
        release.wait(2)

    speaker = Speaker(player=player, on_state=lambda state, text: states.append((state, text)))
    try:
        speaker.begin()
        speaker.enqueue(b"a", "first")
        speaker.enqueue(b"b", "second")
        speaker.finish()
        assert started.wait(2)
        assert not speaker.wait(0)
        next_line = threading.Thread(target=speaker.begin, daemon=True)
        next_line.start()
        release.set()
        next_line.join(2)
        assert not next_line.is_alive()
        speaker.enqueue(b"c", "third")
        speaker.finish()
        assert speaker.wait(2)
        assert played == [b"a", b"b", b"c"]
        assert states == [
            ("speaking", "first"), ("speaking", "second"), ("idle", ""),
            ("speaking", "third"), ("idle", ""),
        ]
    finally:
        release.set()
        speaker.close()
