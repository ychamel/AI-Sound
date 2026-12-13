---
name: headless-browser
description: "Test a web page headless: open a URL in Chromium, run a JS test script in the page (DOM clicks, awaits, Web Audio work), get one JSON line {ok,result,console,errors} plus an optional PNG screenshot at any viewport (390x844 phone by default). AudioContext reaches 'running' with no sound device."
made_by: toolsmith
asked_by: lead-tools
why: drive the static review web page on loopback in tests, including Web Audio playback, with no audio device and no system browser install
---

# headless-browser

Opens a page in a pinned **chrome-headless-shell** (Chrome for Testing 159.0.8154.59), waits for
`load`, runs your script as the **body of an async function** inside the page, optionally takes a
screenshot, and prints exactly one JSON line. The driver is plain Node 24 (`driver.mjs`) talking
to Chromium's DevTools protocol over `--remote-debugging-pipe`. It needs no ports, no node_modules
and no selenium.

The first run downloads the browser (~100 MB) into `$MH_TOOL_DATA/headless-browser/chrome-<ver>/`.
Each run's browser profile is a temporary folder in the same place, deleted when the run ends.

## Run

```
.mh/tools/headless-browser/run.sh <url> <script.js|-> [options]
```

| option | default | meaning |
|---|---|---|
| `--timeout SEC` | 30 | whole-run deadline (launch + load + script + screenshot) |
| `--viewport WxH` | 390x844 | CSS-pixel viewport; width < 600 also turns on mobile emulation (meta viewport is honoured) |
| `--scale N` | 1 | device pixel ratio (`--scale 3` gives a 1170x2532 PNG for 390x844) |
| `--screenshot PATH` | none | PNG, taken after the script finishes |
| `--full-page` | off | screenshot the whole scrollable page, not just the viewport |
| `--wait-for EXPR` | none | JS expression polled (every 50 ms) after `load` until it is truthy, e.g. `window.appReady` |
| `--flag F` | none | extra Chromium flag, can be repeated |

Pass `-` as the script to read it from stdin.

**The script** runs inside the page with `await` available. `return` a JSON-serializable value and
it comes back in `result`. Interact through the DOM (`el.click()`, set `input.value` and
dispatch `input`/`change` events). The script is evaluated with a user gesture, so anything gated
on activation (audio, fullscreen) is allowed.

## Output (stdout, one line)

```json
{"ok":true,"result":<returned value>,"console":[{"type":"log","text":"..."}],
 "errors":[],"url":"...","viewport":"390x844","flags":[...],"screenshot":"path.png"}
```

- `console` holds `console.*` calls from the page plus browser-logged errors (failed resource loads, etc.).
  These do not fail the run.
- `errors` holds uncaught page exceptions (any time during the run), a thrown or rejected test script,
  navigation failure, or a timeout. Any entry here sets `ok:false`.

Exit codes: `0` ok · `1` page error / script threw / navigation failed · `2` timeout · `3` bad arguments.

## Web Audio without a sound device

Flags always passed (also echoed in `flags`):
- `--autoplay-policy=no-user-gesture-required`: `new AudioContext()` starts and `resume()` resolves with no click.
- `--no-sandbox`: this machine's Ubuntu blocks unprivileged user namespaces, so Chromium's sandbox can't start.
  Fine for loopback/test pages. Don't point the tool at untrusted sites.
- `--mute-audio`: nothing reaches the speakers even when a device exists.

You need **no special audio-sink flag and no PulseAudio null-sink**. With no usable output device,
headless Chromium uses its fake audio output on a real-time clock: `state` becomes `"running"` and
`currentTime` advances in wall-clock time. `decodeAudioData` of a 48 kHz stereo PCM16 WAV works.
Note: the default context rate is **44100** on this machine, so decoded buffers are resampled to the
context rate. Use `new AudioContext({sampleRate: 48000})` if the page needs 48 kHz throughout.

## Worked example

`example/` holds a small page and `example/audio-check.js`. The script builds a 1 s 48 kHz stereo
PCM16 WAV in memory, decodes it, plays an `AudioBufferSourceNode` for 300 ms, clicks a button and
returns the clock. `selftest.sh [port]` serves `example/` on 127.0.0.1, runs it at 390x844 and stops
the server:

```
$ .mh/tools/headless-browser/selftest.sh
{"ok":true,"result":{"state":"running","sampleRate":44100,"decoded":{"rate":44100,"channels":2,
 "seconds":0.99998},"currentTime":0.322,"advanced":true},"console":[{"type":"log","text":"played 0.302 s"}],
 "errors":[],"url":"http://127.0.0.1:8765/","viewport":"390x844","flags":[...],
 "screenshot":"$MH_TOOL_DATA/headless-browser/selftest.png"}
```

Against your own server:

```
python3 -m http.server 8000 --bind 127.0.0.1 --directory web/ & srv=$!
.mh/tools/headless-browser/run.sh http://127.0.0.1:8000/ tests/review.js --viewport 390x844 \
    --screenshot "$MH_TOOL_DATA/headless-browser/review.png" --timeout 30
kill $srv
```

Quick one-liner: `echo 'return document.title' | run.sh http://127.0.0.1:8000/ -`

Set `HEADLESS_BROWSER_CHROME_VERSION` to another Chrome for Testing version to pin a different build.
