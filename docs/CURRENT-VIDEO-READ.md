# Reading the current video — NASA lunar explainer

Source: `https://www.youtube.com/watch?v=_T8cn2J13-4` — “How We Are Going to
the Moon - 4K”, 5:31. This is the full read of the current index, not a
sampled highlight reel.

## Evidence in the index

| Layer | Coverage |
|---|---|
| Speech | 879 ASR words, **1.00** |
| Visual | 153 descriptions (2 fixed + 1 motion peak per shot), **no `missing` intervals** |
| OCR | 191 observations, **3.7%** sampled (8 frames/shot) |
| Sound | 35 PANNs events, **1.00** audio coverage |
| Graph | 199 entities, 330 relations, 304 claims, 27 summaries |

Visual coverage is two fixed keyframes plus one optical-flow peak per shot; it
is complete at the shot level, not frame-by-frame. Answers therefore stay
`partial` in wall-clock coverage even when every channel is present.

## The read

### 0:00–0:35 — Apollo legacy

The video opens on a Saturn V at night, then a montage of Apollo launches
(`Apollo 8`, `10`, `11`, `12`, `13`, `14`, `15`, `16`, `17`). The narrator
states that between 1968 and 1972 America launched **nine human missions to the
Moon**, six landed, and **12 men walked** on the surface. Apollo footage shows
the Lunar Module, an astronaut on the surface, and two astronauts with a U.S.
flag.

### 0:35–1:35 — Artemis, Orion and SLS

Artemis is introduced as NASA’s next lunar program: a long-term human presence
on and around the Moon, and preparation for **Mars**. The astronaut is the
design driver.

- **Orion** has three parts: the **crew module** for up to four astronauts, the
  **service module** with life support and propulsion, and the **launch abort
  system**.
- The **Space Launch System** comprises a cargo hold, an exploration upper
  stage, a massive core stage, and two extended solid rocket boosters.
- The fully fueled rocket weighs just over **6 million pounds**; **5.2 million**
  pounds is fuel. It exceeds the Saturn V and is called the world’s most
  powerful rocket.

Launch sequence: four RS-25 engines and two solid boosters ignite; the boosters
separate about **two minutes** after ignition; the core stage separates about
**eight minutes** after launch; the upper stage places Orion in a parking orbit.

### 1:35–2:30 — Leaving Earth

The crew checks systems in parking orbit, then the upper stage fires to escape
Earth’s gravity and intersect the Moon. A diagram labels **240,000 miles** and
**a 3 day journey**. Orion coasts for several days.

### 2:30–3:30 — Pre-staging and Gateway

This is the structural difference from Apollo. Instead of an expendable
command module and a constrained lander, Artemis **pre-stages** equipment with
commercial and international partners: rovers, science experiments, and
human-rated systems on the surface.

A dedicated lunar station, **Gateway**, orbits the Moon. It supports a robust
lunar lander, a communications relay, expandable modules, and a unique **halo
orbit** that also rehearses Mars maneuvers. Unlike Apollo, Gateway can adjust
its orbit to reach every part of the Moon.

### 3:30–4:10 — Arrival, landing and return to Gateway

Orion matches Gateway’s elliptical orbit and docks. Pre-selected crew transfer
to the lunar lander; others remain on Gateway. The lander descends to the
surface and later ascends back to Gateway.

### 4:10–5:00 — Returning to Earth

The crew undocks, fires the engine to leave the halo orbit, and slings Orion
around the Moon onto a multi-day return trajectory. The service module is
released; the crew module turns **heat shield first**. Reentry is at about
**25,000 miles per hour**, with temperatures around **5,000 degrees**. Parachutes
slow the capsule to about **300 mph**, then **20 mph**, before splashdown.

### 5:00–5:31 — Closing

The narrator frames Artemis as the next wave of men and women exploring beyond
low Earth orbit; the Artemis logo closes the video.

## What this proves

- The index supports a coherent whole-video read across **speech, visual, OCR
  and sound**, with timestamps for every claim.
- Completing two fixed frames plus a motion peak per shot removed all `missing`
  visual intervals; the graph rebuilt cleanly after pruning stale entities. OCR
  density rose from 0.9% to 3.7% with 8 frames per shot.
- The read is grounded in the video, not external knowledge: every section
  above has a corresponding claim or observation in the index.

## Honest limits

- OCR is sampled and noisy; absence of text in a shot is not proof no text
  appeared.
- Visual coverage is two fixed frames plus one motion peak per shot, not every
  frame. It does not capture all motion between samples.
- ASR has errors (`jet-sint`, `undoch`, `pre -staging`) that are preserved in
  the index rather than silently corrected.
- PANNs labels include false positives (`Drip`, `Chopping (food)`, `Artillery
  fire`); only labels used by the benchmark were checked.
- The fusion fixtures and this read were authored from the same video, so they
  demonstrate grounded reading, not blind accuracy.

## Reproduce

```bash
python python/svaf_cli.py answer video.svaf 02:45 --window-ms 10000
python python/svaf_cli.py query  video.svaf "Why is Gateway important?" --at 03:33
python python/svaf_cli.py graph-build video.svaf
python python/svaf_fusion_bench.py video.svaf \
  --questions test/fixtures/fusion_nasa_10.json
```
