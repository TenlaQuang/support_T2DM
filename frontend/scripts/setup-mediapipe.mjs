import { copyFileSync, existsSync, mkdirSync, readdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const frontendRoot = join(__dirname, '..');
const srcWasmDir = join(frontendRoot, 'node_modules', '@mediapipe', 'tasks-vision', 'wasm');
const destWasmDir = join(frontendRoot, 'public', 'mediapipe', 'wasm');
const destModelsDir = join(frontendRoot, 'public', 'mediapipe', 'models');
const modelFile = join(destModelsDir, 'pose_landmarker_lite.task');
const MODEL_URL =
  'https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task';

try {
  if (existsSync(srcWasmDir)) {
    mkdirSync(destWasmDir, { recursive: true });
    for (const entry of readdirSync(srcWasmDir)) {
      copyFileSync(join(srcWasmDir, entry), join(destWasmDir, entry));
    }
    console.log('[mediapipe] Copied WASM assets to public/mediapipe/wasm');
  }
} catch (err) {
  console.warn('[mediapipe] Could not copy local WASM assets:', err?.message ?? err);
}

try {
  if (!existsSync(modelFile)) {
    mkdirSync(destModelsDir, { recursive: true });
    const res = await fetch(MODEL_URL);
    if (res.ok) {
      const buf = Buffer.from(await res.arrayBuffer());
      writeFileSync(modelFile, buf);
      console.log('[mediapipe] Downloaded pose_landmarker_lite.task to public/mediapipe/models');
    } else {
      console.warn(`[mediapipe] Model download returned HTTP ${res.status}; CDN fallback will be used.`);
    }
  }
} catch (err) {
  console.warn('[mediapipe] Could not download pose model (CDN fallback will be used):', err?.message ?? err);
}
