# COMMON (part of every Godot brief)

Rules: read WORKER-RULES.md (shared/design). Edit only the files in your brief. Typed GDScript (`class_name Tide…`, static typing, doc comment at top of file saying what it is for), no dead code, no hard-coded cue names/hashes/timing constants in `godot/audio/`. Godot: `/home/ychamel/.local/share/godot-versions/godot-4.7.1`. Run checks headless from the worktree root:
`G=/home/ychamel/.local/share/godot-versions/godot-4.7.1; $G --headless --path godot --import   # once / after adding class_name files`
`$G --headless --path godot -s res://checks/check_<x>.gd` (exit 0 pass, 1 fail, prints one line per assertion). Keep runs short; no GPU. Commit on your branch and message lead the hash.

## Frozen signatures (stubs live in the repo; keep them)
```
TideBank (RefCounted): static open(path)->TideBank; ok:bool; errors:Array[String]; base_dir; sha256:String;
  event(id)->Dictionary; cue(id)->Dictionary; cue_stream(cue_id)->AudioStreamWAV (per-cue duplicate, loop_mode/begin/end set from cue.loop);
  cue_frames(cue_id)->int; score(id)->Dictionary; mix()->Dictionary; scene(id)->Dictionary; scene_trace(id)->Dictionary; stem_stream(score_id,stem_id)->AudioStreamWAV
TideSelection (RefCounted): _init(seed:int); merge_params(event,params)->Dictionary{ok,params,error};
  in_cooldown(event,emitter,frame)->bool; peek(event,emitter,params)->Dictionary{take:Dictionary,count:int}; commit(event,emitter,take_id,frame)->void
TideVoices (RefCounted): _init(max_voices:int); request(event,bus_priority:int,emitter,frame,duration_frames:int=-1)->Dictionary{accepted,reason,stolen:Array[int],voice_id,active};
  begin_release(voice_id,frame,release_frames); end(voice_id); advance(frame)->Array[int] (ended ids); active_count()->int; active_ids_for(event_id)->Array[int]
TideMusicSchedule (RefCounted): _init(score:Dictionary,section:String,level:int); request_level(level,frame)->Dictionary(Decision);
  request_section(section,frame)->Dictionary(Decision); advance(frame)->Array[Dictionary] (decisions applied/cancelled, in order, each with resolved_frame);
  state(frame)->Dictionary{section,level,score_offset,pending_level,pending_section}; seek(frame,history:Array)->void
TideSpatial (RefCounted, static): gain_db(listener:Vector3,emitter:Vector3,reference_m,max_m)->float; pan(listener,yaw:float,emitter)->float
TideDuck (RefCounted, static): db_at(depth_db:float,attack:int,hold:int,release:int,elapsed:int)->float
TideObserver (RefCounted): _init(meta:Dictionary); record(case,op,frame,extra:={}); write(path)->Error; summary()->Dictionary
```
Decision/Play rows: exactly the trace.v1 shapes (`kind,request_frame,due_frame,value,status,resolved_frame,fade_frames,stinger_event_id`; `frame,event_id,emitter,layer,params,status,take_id,cue_id,asset_id,position,gain_db,pitch_st,reason,stolen`).

## Contract excerpts you may need
* Frames: int, 48 kHz, half-open [start,end). Cast JSON numbers with `int()`. Metres, Y up. dB↔linear: `10**(db/20)`; pitch scale `2**(st/12)`.
* Stable selection (trace.v1): per (event_id, emitter) keep successful count (from 0), prior take id, last accepted frame. Drop inside cooldown when `frame − last < cooldown_frames`. Resolve voice budget before advancing sequence; dropped request consumes no take. Eligible takes: exact equality of every `when` key against merged params, authored order; unconditional takes always match. `no_repeat` with >1 eligible: remove last take id. Index = `("%d|%s|%s|%d" % [seed,event_id,emitter,count]).sha256_text().left(7).hex_to_int() % eligible.size()`. `first`: first eligible. Only advance on acceptance. Takes carry gain_db/pitch_st; modulation: numeric parameter drives linear map between `range[0]` (param min) and `range[1]` (param max) onto gain_db/pitch_st; offsets add.
* Quantize (trace.v1): request at current score position → first eligible beat/bar boundary at or after; exact boundary applies immediately; late request targets next boundary, never backdates; looping section's end is a boundary (wraps to start). Pending applied before subsequent input at that frame. One pending request each for level and section; new target supersedes; requesting current value or `cancel` clears (status cancelled, keeps original due_frame, resolved_frame = cancel frame). Same-frame section change starts at destination start, keeps level. Stems with min_level > level are silent but keep advancing (volume 0, never stopped). Section transition rules come from `score.transitions` (from,to,quantize,fade_frames,stinger_event_id?); level uses `score.level_quantize` + `score.fade_frames`. Transport pause freezes frame, state and pending work; resume without drift.
* Bank/Godot (bank.v1): `--bank <path>` after `--`; resolve `audio/<hash>.wav`, traces relative to bank.json; load with FileAccess + `AudioStreamWAV.load_from_buffer`, verify mix_rate 48000, stereo, 16-bit, and frames == asset.frames; no authoring dir/Python reads. Fail with clear error on incompatible/incomplete bank. Voice rules: per-event polyphony overflow steals the oldest instance of that event; global overflow per GOD-006 (plan/godot/DECISIONS-GOD.md); count releasing voices toward cap; music stem players counted/reported separately; never leak voices.
* Engine observations (trace.v1): `engine.json {version:1,engine,driver,sample_rate,bank_sha256,clock,observations:[…],summary}`; each observation has `case,op,wall_us,frame`; transitions add `request_frame,due_frame,observed_frame,error_frames`; plays add `event_id,emitter,take_id,status,voices,cap`. A planned deadline copied into an observed field is invalid. Label Dummy driver. Report overshoot/drift, misses, counts, worst case vs process interval and audio buffer interval.
* Fixture bank for development: `build/godot_fixture/bank/bank.json` produced by `python3 tests/godot/fixture/make_bank.py --out build/godot_fixture` (task G1). Same IDs as authoring.v1: events `ui_accept ui_denied footstep(surface stone|wet_wood, speed, weight) coast(bed) gate_unlock gate_motion(sustain,speed) inside(bed) gull(spatial) arrival(stinger)`, score `causeway` (sections shore, beyond; stems score,pulse,crest), scene `replay`.
