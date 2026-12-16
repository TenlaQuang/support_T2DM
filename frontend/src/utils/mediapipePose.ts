import { FilesetResolver, PoseLandmarker } from '@mediapipe/tasks-vision';

const LOCAL_WASM_ROOT = '/mediapipe/wasm';
const CDN_WASM_ROOT =
  'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.4.0/wasm';
const LOCAL_POSE_MODEL_URL = '/mediapipe/models/pose_landmarker_lite.task';
const CDN_POSE_MODEL_URL =
  'https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task';

let cachedLandmarker: PoseLandmarker | null = null;
let loadingPromise: Promise<PoseLandmarker> | null = null;

async function resolveModelUrl(): Promise<string> {
  try {
    const head = await fetch(LOCAL_POSE_MODEL_URL, { method: 'HEAD' });
    if (head.ok) {
      return LOCAL_POSE_MODEL_URL;
    }
  } catch {
    // Fall back to CDN model URL if local file is unavailable
  }
  return CDN_POSE_MODEL_URL;
}

async function createLandmarkerWithFallback(
  vision: Awaited<ReturnType<typeof FilesetResolver.forVisionTasks>>,
  modelUrl: string
): Promise<PoseLandmarker> {
  const attempts: Array<{ url: string; delegate: 'GPU' | 'CPU' }> = [
    { url: modelUrl, delegate: 'GPU' },
    { url: modelUrl, delegate: 'CPU' },
  ];
  if (modelUrl !== CDN_POSE_MODEL_URL) {
    attempts.push({ url: CDN_POSE_MODEL_URL, delegate: 'CPU' });
  }

  let lastErr: unknown = null;
  for (const cfg of attempts) {
    try {
      return await PoseLandmarker.createFromOptions(vision, {
        baseOptions: {
          modelAssetPath: cfg.url,
          delegate: cfg.delegate,
        },
        runningMode: 'VIDEO',
        numPoses: 1,
        minPoseDetectionConfidence: 0.5,
        minPosePresenceConfidence: 0.5,
        minTrackingConfidence: 0.5,
      });
    } catch (err) {
      lastErr = err;
    }
  }
  throw lastErr ?? new Error('Không thể khởi tạo mô hình nhận diện tư thế MediaPipe Pose.');
}

export async function getPoseLandmarker(): Promise<PoseLandmarker> {
  if (cachedLandmarker) return cachedLandmarker;
  if (loadingPromise) return loadingPromise;

  loadingPromise = (async () => {
    let vision: Awaited<ReturnType<typeof FilesetResolver.forVisionTasks>>;
    try {
      vision = await FilesetResolver.forVisionTasks(LOCAL_WASM_ROOT);
    } catch {
      vision = await FilesetResolver.forVisionTasks(CDN_WASM_ROOT);
    }
    const modelUrl = await resolveModelUrl();
    const landmarker = await createLandmarkerWithFallback(vision, modelUrl);
    cachedLandmarker = landmarker;
    return landmarker;
  })();

  try {
    return await loadingPromise;
  } catch (err) {
    loadingPromise = null;
    throw err;
  }
}
