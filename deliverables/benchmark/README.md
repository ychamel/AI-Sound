# Stable Audio benchmark review files

The WAVs are 44.1 kHz stereo PCM16 playback copies of the PCM24 native masters.
They carry unknown game and pack rights. The sample index records the native
source IDs, model licence and attribution. No listening review has been
recorded. [Benchmark report](../../docs/benchmark.md)

`fp16.json` and `fp32.json` include the matrix, environment, timing, raw audio
metrics, CLAP scores and relative paths into each precision's full store. The
CSV files contain the same take rows. Full native masters and sidecars are
under `$MH_TOOL_DATA/tide-bench/2026-12-13-gtx1660ti/` on the benchmark machine.

`real_generation.json` is the separately measured AC3 worker evidence. The
associated source project is archived under the run's `ac3/` directory.
