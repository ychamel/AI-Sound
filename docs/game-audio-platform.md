# AI-sound | Agent-driven game audio platform

## Goal

Build a reusable, local game audio studio that agents can operate through a CLI and MCP. An agent should be able to compose a soundtrack, create a family of footsteps, score a playable scene, and change one layer without disturbing the parts the owner likes. Deliver working software, original playable audio, a documented interface and a Godot integration.

The first game scene is **The Tide Gate**. The platform must also work when someone asks for a single sound or a portable bank without a game open.

## Product experience

One platform supports two workflows.

1. **Standalone production.** From a brief, create an individual cue, a family of variations, an ambient environment or a piece of music. Audition, revise and export it with the information needed for reuse.
2. **Game integration.** Inspect the target game's events and audio needs, identify missing cues, map them to an audio palette, build the bank, wire it into the scene and test gameplay. Use the included Godot project as the first target.

MetaHarness coordinates the work. Keep the interface small enough for a different project or agent to use without learning the renderer. The game runs from the exported bank without a Python process, a model or a running agent.

### Direction and revision

Start with a project palette. Capture mood, instrument choices, motifs, materials, acoustic spaces, mix priorities, references and elements to avoid. For a new direction, demonstrate two small variations of the same moment. Let the owner pin a source take, composition, performance or mix. A revision should say which events it affects, preserve the approved version for comparison and allow individual changes to be kept or discarded.

> Make this coastal ruin feel ancient and almost alive. Let me hear the gate unlock over the music. Keep the melody, the footsteps and the timing of the reveal.

For this request, adjust the music bus around the chime. Use saved timing and identical takes to make the effect of the edit audible.

## Architecture

```text
MetaHarness agents and project skills
                |
          CLI and MCP
                |
       Shared audio operations
        /          |          \
 Local GPU     Source store    CPU synthesis,
 generator     and index       score and mix renderer
        \          |          /
        Versioned event bank and trace
             /              \
     Browser audition       Godot runtime
             \              /
        Listening examples and test reports
```

### Authoring files

Use versioned, typed documents under source control. Keep editable scores and parameters in text. Derive render graphs and outputs from the authoring data.

| File | Responsibility |
| --- | --- |
| `palette.json` | Sonic identity, shared spaces, style constraints and approved references |
| `scores/<id>.json` | Tempo, meter, harmony, notes, instruments, articulation, sections, stems and transitions |
| `cues/<id>.json` | Source layers, envelopes, pitch, processing, variations and intended use |
| `events/<id>.json` | Parameters, trigger behavior, positioning, selection rules, voice limits and release behavior |
| `mix.json` | Buses, priorities, gain, ducking, spatial settings and routing |
| `scenes/<id>.json` | Initial conditions, timed actions, listener and emitter positions, seed, markers and expected results |

Validate units, bounds, references, routing and loop points before rendering. Use sample frames for audio edits and musical ticks with a tempo map for score timing. Keep independent random sequences per emitter and event. Adding wildlife must leave a recorded footstep performance intact. Persist the resolved timing and take IDs for replay.

### Sound sources and storage

- **Local AI.** Share a warm GPU worker across agent sessions. Support short dry ingredients, sustained textures and musical material. Preserve generated performances as editable layers alongside symbolic material. Queue long jobs with progress, cancellation and concise results.
- **Synthesis and composition.** Use deterministic DSP for precise attacks, tones, envelopes, modulation and transitions. Render an editable score through instruments or samplers. MIDI, SFZ, Faust and VST3 are useful choices where they serve an actual instrument or effect.
- **Recordings.** Ingest original or appropriately licensed source audio, including high-rate recordings for extreme pitch changes. Preserve the native master. Pitch and process from that source before creating a working copy at the delivery rate.

Start with Python, NumPy and SciPy for rendering and analysis. Isolate inference dependencies from the CPU tools. The owner reports that the GPU is available after a restart. Recheck the device and available VRAM. Evaluate the proposed Stable Audio 3.0 models against actual access, audio quality, conditioning support, memory use, sample rate and licensing. Treat those vendor details as unverified until checked. If inference is blocked, record the specific dependency, keep the other paths working and leave the real generation test open.

Store chosen takes by content hash separately from the disposable render cache. Index metadata, tags, duration, pitch, rights and similarity in SQLite. Evaluate CLAP search on representative queries before adopting it. Keep the source, prompt, seed, input hashes, model revision, processing settings, tool versions and rights evidence. Cache by dependency so a change to a bus envelope reuses every unchanged source.

### Musical and gameplay behavior

Support both note-level composition and full audio performances. A motif should survive reharmonization, changes of instrument or a new intensity level. Allow imported or generated musical material to be arranged with authored parts. Derive synchronized stems from a common performance or explicitly aligned recordings. Use one transport for all stems and quantize musical transitions independently from immediate gameplay cues.

| Family | Behavior to support |
| --- | --- |
| Music | Vertical intensity layers, horizontal section changes, stingers, tails and cancellation |
| UI and alerts | Distinct feedback families, clear attacks, priorities and repeat limits |
| Foley and impacts | Material, speed, weight, perspective and variation without immediate repeats |
| Weather and ambience | Continuous beds, changing zones, local emitters and sparse details |
| Creatures and wildlife | Coherent identity across behavior and distance variations |
| Machinery and sustained sounds | Start, sustain, parameter changes, interruption and release |
| Scripted sequences | Timeline markers, synchronization, seek, skip and restoration of the previous mix |

Build shared behaviors for these sound families. The example scene should exercise the core paths below. Keep spoken voice generation outside this first release.

### Agent tools and review

Expose health checks, search, generation, build, audition, checks and export through the same typed operations in the CLI and MCP. Return compact results with artifact paths and clear errors. Provide project skill instructions and example calls. Use the existing `sfx-specialist` expertise for sound design and inspections. Keep score, cue, engine and mix ownership explicit so edits can proceed independently.

Provide a lightweight listening page with refreshed renders, A/B switching on a common playhead, looping, scrubbing, mute, solo and review markers. Combine four kinds of feedback.

1. Measure peaks, onset, DC offset, loop continuity, alignment and loudness over meaningful passages. Check the decoded shipping format.
2. Provide compact waveform, spectrogram and phase diagnostics when relevant.
3. Support timestamped listening notes and optional audio-capable critique. Distinguish listener judgments from measured defects.
4. Replay gameplay traces and test stacked sounds, rapid changes, fatigue, voice budgets and transition timing.

Export audio with stable event IDs, loop frames, routing, transition rules, codecs, hashes and source lineage. Resolve rights for each intended use. A game distribution license may prohibit isolated sample redistribution. Report affected events and exclude unresolved material from release exports.

## Reference scene and reproducible test

Build an original, playable coastal causeway in Godot 4. The player walks between stone and wet wood, approaches a gate, unlocks it and crosses into a different acoustic space. Include spatial emitters, interaction feedback, three musical intensity levels and live state changes. The scene consumes the same bank as the listening tools.

Use a second, fixed 20-second replay of scene events for exact comparisons. At 96 BPM in 4/4 and 48 kHz, a bar is 120,000 frames. The replay has five independently inspectable layers of score, pulse, coastal ambience, steps and gate signal.

| Time | Expected behavior |
| --- | --- |
| 0.00 s | Coast, score and footsteps establish the scene. |
| 6.88 s | Approaching the gate requests the pulse on the next bar. |
| 7.50 s | The pulse enters on bar four unless the player has retreated. |
| 10.00 s | The chime starts immediately. Mix A stays unchanged. Mix B lowers the music bus by 5 dB over 35 ms, holds for 395 ms and releases over 710 ms. |
| 11.14 s | The dry comparison mixes match again. The chime, steps and ambience are identical throughout. |
| 14.60 s | Leaving requests a return to the quieter arrangement. |
| 15.00 s | The pulse releases on the next bar. |

Test quick retreats, repeated unlock attempts, pause and resume, surface changes, zone reversals and late transition requests. Record timing in the actual engine separately from the offline sample comparison. Measure any effect tails separately from dry signals.

## Acceptance criteria

1. From a clean checkout, documented commands run a health check and build an original single cue, a reusable sound family and the full scene. CLI and MCP exercise the same tested operations.
2. A validated palette, score, cues, events, mix and scene trace compile into a portable bank. Invalid source IDs, routing and loop points produce actionable errors. Pins and selective rebuilds preserve unchanged sources.
3. Demonstrate local GPU generation of usable sound and musical material with the actual model, measured warm latency, peak VRAM and rights evidence. With the worker stopped, approved material still renders, previews and exports.
4. Demonstrate an editable original motif, imported or generated audio, aligned stems and three music intensity levels. Verify bar transitions, cancellation, pause and resume against the shared clock.
5. Run The Tide Gate in Godot using the exported bank. Exercise changing surfaces, UI, moving emitters, zoned ambience and gate interaction. Record engine timing, variation selection and voice limits under rapid state changes.
6. Deliver a browser audition page with synchronized A/B, loop, seek, mute and solo. For the 20-second test trace, prove that the 5 dB music dip leaves other sources identical and only changes the dry mix between 10.00 and 11.14 seconds.
7. Provide playable renders, automated audio and engine test results, waveform and spectral diagnostics, and per-asset provenance. Verify game and standalone pack exports respect distinct redistribution rights.

## Delivery

Include setup and run commands, a short walkthrough from brief to bank, a playable Godot example, the standalone audio exports, the audition page, diagnostics, provenance and a test report. Keep the first version focused on local audio production and Godot. Additional middleware integrations and a full DAW are outside this build.

