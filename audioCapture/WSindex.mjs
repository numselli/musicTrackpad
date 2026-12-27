
import { spawn } from "child_process";
import pkg from "fft-js";
import { createServer } from "node:http";
import { WebSocketServer, WebSocket } from "ws";

const { fft, util } = pkg;

const audioSource = "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor";
const sampleRate = 44100;
const fftSize = 1024;

const freqRange = [500, 1000];


// -----------------------------
// WebSocket Server
// -----------------------------

const wsPort = 8765;
const httpServer = createServer();
const wss = new WebSocketServer({ server: httpServer });

wss.on("connection", (ws) => {
  console.log("WS client connected");

  ws.on("close", () => {
    console.log("WS client disconnected");
  });

  ws.on("error", console.error);
});

httpServer.listen(wsPort, () => {
  console.log(`WS server listening on ws://0.0.0.0:${wsPort}`);
});

function broadcastFrequency(freq, magnitude) {
  const message = JSON.stringify({
    type: "frequency",
    hz: Number(freq.toFixed(2)),
    timestamp: Date.now()
  });

  for (const ws of wss.clients) {
    if (ws.readyState === WebSocket.OPEN) {
      ws.send(message);
    }
  }
}


// -----------------------------
// Audio Capture
// -----------------------------

const ffmpeg = spawn("ffmpeg", [
  "-loglevel", "quiet",
  "-f", "pulse",
  "-i", audioSource,
  "-ac", "1",
  "-ar", sampleRate.toString(),
  "-f", "s16le",
  "pipe:1"
]);

let audioBuffer = Buffer.alloc(0);

ffmpeg.stdout.on("data", (chunk) => {
  audioBuffer = Buffer.concat([audioBuffer, chunk]);
  processAudio();
});

ffmpeg.on("error", (err) => {
  console.error("FFmpeg error:", err);
});

// -----------------------------
// FFT Processing
// -----------------------------

function processAudio() {
  const bytesPerSample = 2;

  while (audioBuffer.length >= fftSize * bytesPerSample) {
    const slice = audioBuffer.slice(0, fftSize * bytesPerSample);
    audioBuffer = audioBuffer.slice(fftSize * bytesPerSample);

    const samples = new Array(fftSize);

    for (let i = 0; i < fftSize; i++) {
      samples[i] = slice.readInt16LE(i * 2) / 32768;
    }

    analyzeFFT(samples);
  }
}

function mostFrequent(arr) {
  const counts = new Map();

  for (const item of arr) {
    counts.set(item, (counts.get(item) ?? 0) + 1);
  }

  let result;
  let maxCount = 0;

  for (const [item, count] of counts) {
    if (count > maxCount) {
      result = item;
      maxCount = count;
    }
  }

  return arr.length ? { item: result, count: maxCount } : null;
}
var arra = []
var counter = 0
function analyzeFFT(samples) {
  const phasors = fft(samples);
  const magnitudes = util.fftMag(phasors);
  const frequencies = util.fftFreq(phasors, sampleRate);

  const both = frequencies.map(function (f, ix) {
    return {frequency: f, magnitude: magnitudes[ix]};
  });

  if (both.every(a=>a.magnitude===0)) return;
  const filter = both.filter(freq=> freq.frequency >= freqRange[0] && freq.frequency <= freqRange[1])

  const high = filter.sort((a,b)=> a.magnitude-b.magnitude)
  arra.push(high[0].frequency)
  counter ++;
  if (counter == 15){
    const mo = mostFrequent(arra)
    console.log(mo)
    broadcastFrequency(mo.item);
    counter=0;
    arra=[]
  }
}

// -----------------------------
// Shutdown
// -----------------------------

process.on("SIGINT", async () => {
  console.log("Shutting down...");

  ffmpeg.kill("SIGINT");

  wss.clients.forEach(ws => ws.close());
  wss.close();
  httpServer.close();

  process.exit(0);
});
