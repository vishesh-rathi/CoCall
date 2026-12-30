// Runs the voice page's player worklet outside a browser, for tests/voice/test_page_worklet.py.
// Reads the page from argv[2] and a JSON script on stdin: a list of steps, each
// {"send": message} (a port message; "pcm" carries {"segment", "length", "value"}) or
// {"run": samples} (render that many samples). Prints {"reports": [...], "out": [...]}, where
// `out` is each rendered sample, rounded.
import { readFileSync } from "node:fs";

const html = readFileSync(process.argv[2], "utf8");
const source = html.match(/const WORKLET = `([\s\S]*?)`;/)[1];
const SAMPLE_RATE = 16000;
const reports = [];
let Player = null;

class AudioWorkletProcessor {
  constructor() { this.port = { postMessage: (m) => reports.push(m), onmessage: null }; }
}
const body = source.replace(/\$\{([^}]*)\}/g, (_m, expr) => String(eval(expr)));
new Function("AudioWorkletProcessor", "registerProcessor", "sampleRate", body)(
  AudioWorkletProcessor, (_name, cls) => { Player = cls; }, SAMPLE_RATE);

const player = new Player();
const out = [];
const steps = JSON.parse(readFileSync(0, "utf8"));
for (const step of steps) {
  if (step.send) {
    const m = step.send;
    if (m.type === "pcm") {
      const samples = new Float32Array(m.length).fill(m.value);
      player.port.onmessage({ data: { type: "pcm", segment: m.segment, samples } });
    } else {
      player.port.onmessage({ data: m });
    }
  } else {
    for (let done = 0; done < step.run; done += 128) {
      const frame = new Float32Array(Math.min(128, step.run - done));
      player.process([], [[frame]]);
      for (const v of frame) out.push(Math.round(v * 1000) / 1000);
    }
  }
}
process.stdout.write(JSON.stringify({ reports, out }));
