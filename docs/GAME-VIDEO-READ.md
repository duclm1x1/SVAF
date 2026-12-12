# Reading the current game video — GTA 6 bank heist

Source: `https://www.youtube.com/watch?v=ad0ujb_wCXM` — “Solo GTA 6 Bank Vault
Heist Where Nobody Can Interrupt Me”, 15:25. This is the full shot-level read of
the index, not the earlier 20-keyframe sample.

## Evidence in the index

| Layer | Coverage |
|---|---|
| Speech | 2,365 ASR words, **1.00** |
| Visual | 160 shot frames + 20 curated + 147 motion peaks = **327 descriptions** |
| Visual coverage | 160 partial intervals, 10.8 s sampled, **0 `missing`** |
| OCR | 2,193 observations, **4.1%** sampled (8 frames/shot) |
| Sound | 386 PANNs events, **1.00** audio coverage |
| Graph | 500 entities, 2,309 relations, 1,122 claims, 37 summaries |

The 20 curated keyframes remain in the index because they carry the visual
benchmark facts (vault, clothing store, pickup truck, orange bag); the 160 fixed
frame descriptions cover every shot, and 147 optical-flow motion peaks add action
(map/pause screens are filtered out).

## The read

### 0:00–1:15 — Prep in the vault and the clothing store

The player opens inside a high-security vault lockbox room, smoking a cigar;
the subtitle says this is “the highest security vault in Leonida.” The opening
establishes the plan: rob the vault, take time with the bags, and avoid the
usual messy exit.

The prep section moves to a clothing store with mannequins, hostages on the
floor, and an ALPHA sportswear display. The player says the prep is thin — no
gym, no extra outfit from a robbery — and the map shows the route and security
vans. Marnie unlocks the security-van tips; a tip costs **10k** and marks a
van’s live location.

### 1:15–2:30 — Sticky bombs, cameras and the bank door

The workbench is covered with tools, wires, spray cans, and **sticky bombs**; the
player stockpiles them. The map marks Lombank Downtown and the approach. At the
bank, the door reads **Business Access Only** with a **LOMBANK** sign; the
narrator plans to pop the door, neutralize cameras, and avoid the CCTV marker.

### 2:30–4:30 — Bank floor, office and lobby

The player moves through a glass-walled office with a meeting table, then the
bank lobby. Hostages sit and lie on the floor; a security guard stands nearby.
The narrator notes the alarm has not gone off yet, so the vault is delayed. The
front desk is the next objective.

### 4:30–7:00 — Vault, safes and the pickup truck

The vault door and safe-deposit boxes dominate this section. Stepping into the
vault triggers the alarm; the player works the front desk and the small safes.
The garage contains a **black pickup truck**; the narrator plans to drive it
inside the bank as a getaway. C4 opens the small safes; the cash counter and
marked bills are the target.

### 7:00–10:00 — Second run, outfit and escape

The video cuts to a second run: a pastel linen suit and slip-ons are selected,
the player changes appearance, and the approach is repeated with a
**non-lethal** finish. Police respond; the escape uses a **white box truck**
blocking the alley and a chase through Downtown.

### 10:00–13:00 — Security room and the vault code

The apartment hallway has a framed beach picture; the security-room letter
contains **Safe code: 1561**. The player enters the teller line, threatens the
staff, and returns to the vault. The alarm and sirens are active; the lobby is
cleared while the safes are looted.

### 13:00–15:25 — Final take and exit

The player opens safe-deposit boxes while carrying an **orange bag**. The take
climbs past the promised **205k**. The exit is calm: change clothes, walk out,
call **RydeMe**, and use the map to leave. The final map screen shows Jason &
Lucia and the cash total.

## What this proves

- Every one of the 160 shots now has a visual description, plus 147 motion peaks
  and the 20 curated keyframes for benchmark facts.
- The graph is larger and still verifies: 500 entities, 2,309 relations, 1,122
  claims, 37 summaries.
- Fusion, visual and sound checks still pass after the rebuild:
  **10/10 fusion**, **20/20 visual (MRR 0.65)**, **10/10 sound**.

## Honest limits

- One frame per shot is not full motion; fast cuts and actions between frames
  are missed.
- OCR is 4.1% sampled with 8 frames per shot; absence of text in a shot is not
  proof no text appeared.
- ASR errors and game-specific spellings are preserved.
- PANNs false positives remain in the sound layer.
- The read and fusion fixtures were authored from the same video; this is
  grounded reading, not blind accuracy.
