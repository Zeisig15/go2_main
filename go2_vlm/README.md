# go2_vlm: drive the Go2 with a vision-language model

Course exercise "3. Use a VLM":

| | exercise | what you change |
|---|---|---|
| 3.1 | simply ask for a velocity | `prompts/3_1_velocity.txt` |
| 3.2 | prompt engineering | new files in `prompts/`, compare runs |
| 3.3 | draw into the image | `overlay.draw_arrows()` and `decide.CHOICES` |

## How it works

Stop, look, ask, act - one step at a time:

1. the dog stands still
2. a fresh camera frame is shrunk to 1024 px, the overlay is drawn on it, and it goes to Claude with your prompt
3. the answer (JSON, schema enforced by the API) becomes `(vx, vyaw)`, clamped to 0.3 m/s and 0.6 rad/s
4. that velocity is held for `--act-s` seconds (re-sent at 10 Hz: the bridge zeroes it after 250 ms), then stop

No answer, an error, or a refused move: the dog stops. Ctrl+C or a killed process: the dog stops.

| file | |
|---|---|
| `__main__.py` | the loop, the sources (bridge, webcam, folder), dry run and live |
| `vlm.py` | one request to Claude: image + prompt in, JSON out |
| `decide.py` | answer schemas and answer -> velocity (`CHOICES` for 3.3) |
| `overlay.py` | what is drawn into the image (3.3) |
| `bridge.py` | camera frames and move/stop through `go2_bridge` |
| `runlog.py` | every run is saved in `runs/` |

## Setup

```bash
pip install -r requirements_vlm.txt
ant auth login          # or: export ANTHROPIC_API_KEY=...
```

Every request is billed. One step is one image, roughly a few thousand input tokens.

## Run

Dry run is the default: commands are printed, never sent.

```bash
python -m go2_vlm --source webcam                        # laptop camera
python -m go2_vlm --source folder --images my_shots/     # saved pictures, repeatable
python -m go2_vlm --source bridge                        # the dog's camera, dog does not move
python -m go2_vlm --source bridge --live                 # the dog moves
```

Useful options: `--prompt <name>` (a file in `prompts/` or a path), `--answer velocity|choice`,
`--overlay none|arrows`, `--steps 10`, `--act-s 1.0`, `--effort low|medium|high`, `--label <text>`.

`--live` only works with `--source bridge`: only the dog's own camera may steer the dog.

### Before `--live`

- remote control in your hand, `L2+B` damps the dog
- 2-3 m clear around it, the phone app disconnected
- `go2_bridge` running, the dog standing (`cli_client.py action stand_up`)
- the same prompt tried in a dry run with `--source bridge` first

## Comparing prompts (3.2)

Use `--source folder` with the same pictures for every prompt: then only the prompt differs.
Each run folder in `runs/` holds `settings.json` (prompt text included), `steps.jsonl`
(answer, latency, what was sent) and `NNN_sent.jpg` (exactly what the VLM saw).
