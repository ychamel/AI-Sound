## Example sound design notes

### Design judgments

Try `moment_glass` and `moment_bronze` from the same playhead. At one second the
bolt clears. Glass pairs 784 and 789 Hz for a five-beat-per-second shimmer.
Its inharmonic upper modes die away first. I chose glass for the crossing to
leave space below for the pulse. Bronze moves the beating pair to 294 and
297 Hz and softens the clapper. Choose it when the weight of the gate matters
more than the instant it opens.

On granite a low heel thump drives a brief spray of grit. A second scrape
marks the roll onto the toe. Wet timber damps the spray and flexes lower.
A delayed falling creak suggests a fastener shifting as the board bends.
The surf spreads across the parapet in overlapping swells. Inside the gate
the wind narrows to two resonances at 73 and 151 Hz.

These are design intentions. Listening in the scored scene remains open.

### Measurements

Core `render_cue` at 48 kHz, before routing, with no native sources.
Peak and RMS use both channels over the whole cue. Centroid weights the
frequency bins by the channel mean of absolute NumPy real FFT magnitudes,
without a window. Onset is the first zero-based frame where either channel
exceeds 0.01 in absolute amplitude.

| Cue | Peak | RMS | Centroid (Hz) | Onset (frames) |
| --- | ---: | ---: | ---: | ---: |
| arrival_hit | 0.3542 | 0.0519 | 1203 | 197 |
| coast_bed | 0.2440 | 0.0480 | 3068 | 257 |
| footstep_stone_a | 0.3290 | 0.0537 | 4133 | 2 |
| footstep_stone_b | 0.3970 | 0.0462 | 3614 | 3 |
| footstep_stone_c | 0.4874 | 0.0516 | 4647 | 3 |
| footstep_wood_a | 0.3290 | 0.0508 | 1008 | 14 |
| footstep_wood_b | 0.3254 | 0.0488 | 910 | 24 |
| footstep_wood_c | 0.3079 | 0.0482 | 1123 | 15 |
| gate_chime | 0.5304 | 0.0584 | 2552 | 6 |
| gate_chime_bronze | 0.4828 | 0.0593 | 822 | 3 |
| gate_motion_loop | 0.2186 | 0.0743 | 1419 | 107 |
| gate_motion_release | 0.3035 | 0.0489 | 1557 | 4 |
| gate_motion_start | 0.3455 | 0.0495 | 3652 | 5 |
| gull_a | 0.2367 | 0.0827 | 2305 | 118 |
| gull_b | 0.2398 | 0.0833 | 2122 | 134 |
| inside_bed | 0.2057 | 0.0577 | 1136 | 292 |
| ui_accept | 0.2185 | 0.0493 | 1019 | 5 |
| ui_denied | 0.2362 | 0.0404 | 1285 | 10 |

After PCM16 encoding and decoding, the larger channel seam step relative to
its median absolute step was 0.029 for coast, 1.867 inside and 0.059 for the
winch. Profile A with decoded assets and music omitted peaked at 0.3472 in
replay (33 steps) and 0.4442 in stress (14 dropped retries).

### Headroom estimate

If each of the two active replay stems peaks at or below unity after stem
gain, the music bus at −12 dB adds at most 0.5024. Even coincident peaks
then sum to at most 0.8496 in either profile. The causeway score was absent
in this checkout. Measure both complete mixes after integration.
