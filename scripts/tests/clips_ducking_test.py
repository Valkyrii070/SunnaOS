"""Check which tracks can turn down music in the Clips mix."""

import os
import sys
from pathlib import Path

if os.geteuid() == 0:
    sys.exit("not as root")
repo = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(repo / "apps"), str(repo / "shell")]
import huginn_clips as hc  # noqa: E402

project = hc.new_project()
project["duck"] = True
project["tracks"].append({"id": "a3", "kind": "audio", "name": "Game Sound", "role": ""})
project["media"] = [
    {"id": "music", "kind": "audio", "audio": True},
    {"id": "game_video", "kind": "video", "audio": True},
    {"id": "game_audio", "kind": "audio", "audio": True},
    {"id": "narration", "kind": "audio", "audio": True},
]
music = hc.blank_clip("c1", "music", "a1", 0, 0, 20)
project["clips"] = [
    music,
    hc.blank_clip("c2", "game_video", "v1", 0, 0, 20),
    hc.blank_clip("c3", "game_audio", "a3", 1, 0, 18),
]
mix = hc.Builder(project, 1920, 1080)
assert hc.duck_spans(project) == [], "Game sound must not create ducking spans"
assert mix.sound_filters(music, 0, 600) == [], "Game sound must leave the music level steady"

voice = hc.blank_clip("c4", "narration", "a2", 5, 0, 3)
project["clips"].append(voice)
assert hc.duck_spans(project) == [(5, 8)], "Only the narration should create a ducking span"
filters = "".join(mix.sound_filters(music, 0, 600))
assert "138=0.00;150=-12.00;240=-12.00;252=0.00" in filters, filters

voice["mute"] = True
assert mix.sound_filters(music, 0, 600) == [], "Muted narration must leave the music level steady"
voice["mute"] = False
next(t for t in project["tracks"] if t["id"] == "a1")["solo"] = True
assert mix.sound_filters(music, 0, 600) == [], "Narration excluded by solo must leave the music level steady"
print("Clips ducking passed: gameplay, narration, mute, and solo")
