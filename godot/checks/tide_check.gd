class_name TideCheck
extends RefCounted
## Tiny assertion collector for headless check scripts: one printed line per assertion, exit code 1 on any failure.

var failures: int = 0
var total: int = 0

func expect(cond: bool, label: String) -> void:
	total += 1
	if cond:
		print("ok   ", label)
	else:
		failures += 1
		print("FAIL ", label)

func expect_eq(actual: Variant, expected: Variant, label: String) -> void:
	total += 1
	if typeof(actual) == typeof(expected) and actual == expected:
		print("ok   ", label)
	else:
		failures += 1
		print("FAIL ", label, " expected=", expected, " actual=", actual)

func expect_near(actual: float, expected: float, tolerance: float, label: String) -> void:
	total += 1
	if absf(actual - expected) <= tolerance:
		print("ok   ", label)
	else:
		failures += 1
		print("FAIL ", label, " expected=", expected, " actual=", actual)

## Prints the summary line and returns the process exit code.
func finish(name: String) -> int:
	print("%s: %d/%d passed" % [name, total - failures, total])
	return 1 if failures > 0 else 0
