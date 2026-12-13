# Core internal interfaces (tide/core/*)

Normative contracts for Core tasks. Public seams (`validate/build/compare/revision`) are in
`$SH/design/interfaces/python.v1.md`; trace/mix semantics in `trace.v1.md`; bank in `bank.v1.md`
(`SH=/home/ychamel/Projects/MetaHarness-next/.dev/mh-home/goals/t_ejowyf4n3nvr/shared`).
`Doc = dict`, `Audio` = float32 (frames,2) array. Every error is `tide.common.TideError`.

## Decisions (COR-, see plan/core/DECISIONS-COR.md)
COR-001 layout, COR-003 noise seeds, COR-005 asset id = sha256 of the PCM16 WAV bytes, COR-006 dependency keys,
COR-007 spatial law, COR-008 duck combination, COR-009 review layers, COR-010 modulation, COR-012 loops.

## Modules and signatures

```python
# ports.py (DONE, lead) Ports(sources: SourcePort, music: MusicPort); default_ports(project) -> Ports

# project.py            (T2)
@dataclass(frozen=True)
class Project:
    root: Path
    docs: dict[str, dict[str, Doc]]      # kind -> id -> doc; palette/mix: ids "palette id"/"mix" key = doc id or "mix"
    files: dict[tuple[str, str], str]    # (kind,id) -> project-relative posix path
    def doc(self, kind, id) -> Doc        # TideError BAD_REFERENCE if absent
load_project(root: Path) -> Project      # reads palette.json, mix.json, {scores,cues,events,scenes}/<id>.json;
                                         # schema-validates each file, id must equal filename; first problem raised.
# mix is stored under docs["mix"]["mix"], palette under docs["palette"][doc["id"]].

# deps.py               (T2)
closure(project, target: str) -> Closure  # target "cue:x"|"event:x"|"score:x"|"scene:x"
@dataclass(frozen=True) class Closure:
    target: str; cues: list[str]; events: list[str]; scores: list[str]; scenes: list[str]
    sources: list[str]                    # source ids reachable (cues' source layers, score instruments/performances)
parse_target(target) -> tuple[str, str]
# event closure: its takes' cue ids + start/release cues. scene: all events in play actions AND all events
# whose `family`/id the scene bank needs = EVERY event in the project ("scene build includes every live
# gameplay event"), the scene's score + stinger events of its transitions. score: stems' sources + stinger events.

# validate.py           (T2)
class ValidationFailed(TideError): errors: list[TideError]   # code of first; message "N problems; first: ..."
validate_project(project, ports, target=None) -> list[TideError]  # all semantic problems, [] if valid
validate(project: Path, target: str | None = None, *, ports: Ports | None = None) -> Doc  # public {valid,documents}

# dsp.py / cue_render.py (T1)
render_cue(cue: Doc, read_source: Callable[[str], Native]) -> Audio   # deterministic, exactly cue["frames"] frames
def layer_seed(cue_seed: int, cue_id: str, index: int) -> int
resample_pitch(x, st) -> Audio ; pan_stereo(...) ; apply_envelope ; lowpass ; make_loopable(audio, loop)

# selection.py          (T4)
class SelectionState: per (event_id, emitter): count, last_take_id, last_frame
select_take(event: Doc, params: Doc, state, seed: int, emitter: str) -> Doc | None
merge_params(event, supplied) -> Doc   # defaults, unknown-name/domain errors (TideError BAD_REFERENCE/INVALID_INPUT)

# trace.py              (T4)
compile_trace(project: Project, scene_id: str, assets: dict[str,dict], music: dict[str,Doc],
              mix: Doc, ports: Ports) -> Doc
    # `assets`: cue_id -> {"asset_id": hash, "frames": int, "loop": [s,e]|None}; `music`: score_id -> compiled score
    # Returns the resolved trace JSON (trace.v1.md shape). Depends on mix ONLY via mix["max_voices"] and bus priorities/parents.

# mixer.py              (T5)
@dataclass class MixResult: layers: dict[str, Audio]  (post-duck, per profile); pre_duck: dict[str, Audio]; mix: Audio;
                            duck_gain: dict[str, np.ndarray]  # per bus, float64 linear, length frames
render_scene(trace: Doc, bank_view: BankView, profile: str, *, resolve_cache...) -> MixResult
# BankView (dataclass in mixer.py): events: dict[str,Doc]; cues: dict[str,Doc(asset_id,loop)]; assets: dict[str,Audio decoded];
#   scores: dict[str,Doc]; mix: Doc; emitters/listener come from the trace.
duck_envelope(frames:int, triggers:list[int], duck: Doc) -> np.ndarray  # dB-linear per trace.v1.md fixed proof

# pins.py (T6) pin store + resolve_pin
# cache.py              (T6)
class Cache: __init__(root: Path); get_audio(key)->Audio|None; put_audio(key,audio); metrics: hits/misses by stage
# bank.py               (T6) assemble bank dict + write audio/<hash>.wav, lineage, sources, rights contribution
# build.py              (T6) build(project, out, target, pin=None, *, ports=None) -> Doc
# compare.py            (T7) compare(bank, out, trace=None, *, ports=None) -> Doc
# revision.py           (T8) revision(project, out, action, name, items=None, *, ports=None) -> Doc
```

## Shared definitions
* Stable ids/seed/selection exactly as `trace.v1.md` "Stable selection". Procedural noise seed (COR-003): first 8 bytes
  big-endian of SHA-256(`<cue.seed>|<cue_id>|layer|<index>`) -> `numpy.random.Generator(PCG64(seed))`.
* Cue-render cache key (COR-006): `digest({"r":RENDERER_REV,"cue":doc,"src":{source_id: record sha}})`.
* Decibels linear amplitude `10**(db/20)`. Pan law constant-power: angle=(pan+1)*pi/4, L=cos, R=sin (mono layer).
* Bus effective gain = product of gain_db along the parent chain to master (static, applied once).
