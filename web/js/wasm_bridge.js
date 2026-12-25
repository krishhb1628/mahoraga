export const MOVE_TO_ID = { L: 0, R: 1, H_L: 2, H_R: 3, U: 4 };
export const ID_TO_MOVE = ["L", "R", "H_L", "H_R", "U"];
export const TECH_TO_ID = { BLACK_FLASH: 0, CLEAVE: 1, HOLLOW_PURPLE: 2, DOMAIN: 3 };
export const ATK_ID_TO_NAME = ["BLUE", "GOLD", "OVERHEAD_TELEGRAPH", "WORLD_SLASH"];
export const POSE_CODE_TO_MOVE = {
  1: "L",
  2: "R",
  3: "H_L",
  4: "H_R",
  5: "U",
  6: "PURPLE_HOLD",
  7: "DOMAIN_HOLD",
  8: "DOUBLE_THRUST",
  9: "CLEAVE_GESTURE",
};

export const JOINT_ORDER = [
  "nose",
  "left_shoulder",
  "right_shoulder",
  "left_elbow",
  "right_elbow",
  "left_wrist",
  "right_wrist",
  "left_hip",
  "right_hip",
  "left_knee",
  "right_knee",
  "left_foot",
  "right_foot",
];

const REASON_MAP = ["", "anti_turtle", "technique", "ngram", "resistance", "handedness"];
const decoder = new TextDecoder();

export const rustCore = {
  ready: false,
  exports: null,
  memory: null,

  f32Raw() {
    const ptr = this.exports.get_raw_landmarks_ptr();
    return new Float32Array(this.memory.buffer, ptr, JOINT_ORDER.length * 4);
  },

  f32Smoothed() {
    const ptr = this.exports.get_smoothed_out_ptr();
    return new Float32Array(this.memory.buffer, ptr, JOINT_ORDER.length * 3);
  },

  f32State() {
    const ptr = this.exports.get_state_out_ptr();
    return new Float32Array(this.memory.buffer, ptr, 32);
  },

  f32Particles(count) {
    const ptr = this.exports.get_particles_out_ptr();
    return new Float32Array(this.memory.buffer, ptr, count * 14);
  },

  readBanner() {
    const ptr = this.exports.get_banner_ptr();
    const len = this.exports.get_banner_len();
    const reasonId = this.exports.get_banner_reason();
    const bytes = new Uint8Array(this.memory.buffer, ptr, len);
    return {
      bannerText: decoder.decode(bytes),
      reason: REASON_MAP[reasonId] || "adaptation",
    };
  },
};

export async function initRustCore() {
  if (rustCore.ready) return true;
  try {
    const url = new URL("../wasm/mahoraga_core.wasm", import.meta.url);
    let result;
    if (WebAssembly.instantiateStreaming) {
      try {
        result = await WebAssembly.instantiateStreaming(fetch(url), {});
      } catch {
        const resp = await fetch(url);
        const buf = await resp.arrayBuffer();
        result = await WebAssembly.instantiate(buf, {});
      }
    } else {
      const resp = await fetch(url);
      const buf = await resp.arrayBuffer();
      result = await WebAssembly.instantiate(buf, {});
    }
    rustCore.exports = result.instance.exports;
    rustCore.memory = result.instance.exports.memory;
    rustCore.ready = true;
    return true;
  } catch (err) {
    console.warn("Rust WASM fallback to JS:", err);
    return false;
  }
}
