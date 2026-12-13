class_name TideDuck
extends RefCounted
## Computes the dB envelope for a timed music duck.

## depth_db is in decibels; attack, hold, release, and elapsed are frame counts at 48 kHz.
static func db_at(depth_db: float, attack: int, hold: int, release: int, elapsed: int) -> float:
	if attack < 0 or hold < 0 or release < 0 or elapsed < 0:
		return 0.0
	var hold_end := attack + hold
	var envelope_end := hold_end + release
	if elapsed == 0 or elapsed >= envelope_end:
		return 0.0
	if attack > 0 and elapsed < attack:
		return depth_db * float(elapsed) / float(attack)
	if elapsed < hold_end:
		return depth_db
	if release == 0:
		return 0.0
	var release_progress := float(elapsed - hold_end) / float(release)
	return depth_db * (1.0 - release_progress)
