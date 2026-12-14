# Ambient noise clips

Real recordings mixed into a simulated call's audio (`conditions.ambient`). Each is a 5 s clip from the
[ESC-50](https://github.com/karoldvl/ESC-50) dataset (Piczak, 2015), converted to mono 24 kHz WAV. The clips come from
Freesound; ESC-50 is licensed CC BY-NC 4.0 (individual clips have their own Creative Commons licenses, see the
dataset's `meta/esc50.csv`), so use them for internal evaluation, not in a commercial product, without checking each one.

| name | ESC-50 file |
|---|---|
| engine | 1-18527-B-44 |
| rain | 1-54958-A-10 |
| vacuum_cleaner | 1-19872-A-36 |
| keyboard_typing | 1-84393-A-32 |
| washing_machine | 1-32373-A-35 |

## Sounds for the named line conditions

The UI's noise and second-speaker options each play one of these (`NOISE_SOUND` and `SECOND_SPEAKER_SOUND` in
`conditions.py`). Each is a mono 24 kHz WAV trimmed to its most even stretch, with 10 ms fades at its ends so it loops
without a click. Freesound files were taken as the site's public preview MP3s, so they are lossy; fine for a background
bed, not for judging fidelity.

| level | name | source | licence |
|---|---|---|---|
| noise 1 | `cafe` | Freesound 508874 "busy south indian restaurant", SoundEnsemble, New Delhi | CC0 |
| noise 2 | `street` | Freesound 263636 "India Streets NewDelhi City", Alcappuccino, New Delhi | CC0 (licence link seen on the page) |
| noise 3 | `busy_office` | an "Office noise" clip from a downloaded video, 17 s, looped | **not confirmed** |
| second speaker 1 | `tv_behind` | a recording of Hindi TV from another room, made by the project's owner | own recording |
| second speaker 2 | `talker_nearby` | archive.org "Communication Skills", Prof. V. Viswanadham, Hyderabad (one Indian-English speaker) | CC0 (archive.org metadata) |
| second speaker 3 | `others_talking_over` | Freesound 516660 "World Book Fair inside indoor crowd", SoundEnsemble, New Delhi | CC0 |

The five clips above this section (`engine` and the rest) are ESC-50 and stay as explicit `ambient` choices.
