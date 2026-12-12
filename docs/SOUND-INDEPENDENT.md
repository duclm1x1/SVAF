# Independent sound benchmark — ESC-50 clips

The YouTube sound check is circular (questions came from detected events). This
benchmark uses **ESC-50**, a human-labeled environmental-sound dataset, and is
independent of the video.

Source: `https://github.com/karolpiczak/ESC-50` (audio mirror; check the dataset
license before commercial use). Ten clips, one per category:

| Category | Expected label | PANNs top-5 contains |
|---|---|---|
| siren | siren | Fire engine (siren), Emergency vehicle, Vehicle, Police car, **Siren** |
| engine | engine | Vehicle, **Engine**, Train, Rail transport, Railroad car |
| dog | dog/bark | Music, Domestic animals, Animal, **Dog**, Bow-wow |
| footsteps | footstep/walk | **Walk, footsteps**, Speech, Animal, Patter, Run |
| glass_breaking | glass/shatter | **Shatter**, **Glass**, Breaking, Music, Chink |
| clock_alarm | alarm/clock | **Alarm clock**, **Alarm**, **Clock**, Telephone bell, Telephone |
| thunderstorm | thunder/rain | **Thunder**, **Thunderstorm**, **Rain**, Raindrop, Rain on surface |
| car_horn | horn | **Vehicle horn, car horn, honking**, Vehicle, Toot, Car, Outside |
| church_bells | bell | **Church bell**, **Bell**, Music, Change ringing |
| airplane | aircraft/airplane | Vehicle, **Aircraft**, Aircraft engine, **Fixed-wing aircraft, airplane**, Jet engine |

**Top-5 accuracy: 10/10.**

Caveats:

- ESC-50 has no gunshot class; gunfire is covered only by the (circular) YouTube
  check, so a real gunfire benchmark still needs AudioSet clips.
- Ten clips is a smoke test, not a mAP evaluation.
- PANNs labels are coarse; top-5 permits plausible synonyms.

Reproduce:

```bash
python python/svaf_sound_esc50.py --data-dir esc50 --output esc50-results.json
```
