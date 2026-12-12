# Sound-event benchmark — PANNs on the 15-minute game video

Source: same GTA 6 YouTube video (`ad0ujb_wCXM`), full 15:25 audio.

Model: PANNs `Cnn14_mAP=0.431` (AudioSet, 527 classes), 1 s windows / 0.5 s hop,
top-5 labels per window, threshold 0.2. This is semantic sound classification,
not a language model: DeepSeek cannot hear audio.

## Detected

- 386 merged sound events
- labels include **Gunshot, gunfire**, **Machine gun**, **Police car (siren)**,
  **Siren**, **Ambulance (siren)**, **Music**, **Vehicle**, **Truck**,
  **Walk, footsteps**, **Door**, **Car alarm**, **Speech**.

## 10-question check

Questions are time-pinned (`test/fixtures/sound_qa_10.json`):

| At | Question | Result |
|---|---|---|
| 05:46 | gunfire? | Gunshot, gunfire |
| 14:06 | gunfire? | Gunshot, gunfire |
| 06:12 | sirens? | Siren / Police car |
| 00:25 | music? | Music |
| 10:55 | music? | Music |
| 12:03 | sirens? | Siren / Ambulance |
| 06:11 | vehicle? | Vehicle / Emergency vehicle |
| 08:27 | vehicle? | Vehicle |
| 13:44 | music? | Music |
| 15:23 | music? | Music |

**Retrieval accuracy: 10/10.**

## Independent check — ESC-50

Ten human-labeled ESC-50 clips (siren, engine, dog, footsteps, glass,
clock alarm, thunderstorm, car horn, church bells, airplane) score **10/10**
top-5. Details: `docs/SOUND-INDEPENDENT.md`.

## Read this honestly

- The questions were chosen after inspecting the detected events, so this is a
  retrieval/grounding check, not an independent sound-accuracy benchmark.
- No human-labeled sound set was used. A proper benchmark needs AudioSet/ESC-50
  clips with known labels.
- The model is opt-in (`ingest-v2 --sound` or `SVAF_SOUND=on` + `sound-events`);
  it is heavy for long files.
- AudioSet labels are coarse and sometimes wrong (e.g. animal noises on game
  audio).
- ESC-50 has no gunshot class, so gunfire accuracy is not independently tested.

## Reproduce

```bash
python python/svaf_cli.py ingest-v2 video.mp4 --profile balanced --sound
python python/svaf_sound_bench.py path/to/video.svaf
```
