// Conversões de cor usadas pela interface

export function clamp(v, a, b) { return Math.min(b, Math.max(a, v)); }

export function hexToRgb(hex) {
  const h = (hex || "#000000").replace("#", "");
  return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
}

export function rgbToHex(r, g, b) {
  return "#" + [r, g, b].map((v) => clamp(Math.round(v), 0, 255).toString(16).padStart(2, "0")).join("");
}

// h: 0-360, s/v: 0-1
export function hsvToRgb(h, s, v) {
  const f = (n) => {
    const k = (n + h / 60) % 6;
    return v - v * s * Math.max(0, Math.min(k, 4 - k, 1));
  };
  return [f(5) * 255, f(3) * 255, f(1) * 255];
}

export function rgbToHsv(r, g, b) {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
  let h = 0;
  if (d) {
    if (max === r) h = ((g - b) / d) % 6;
    else if (max === g) h = (b - r) / d + 2;
    else h = (r - g) / d + 4;
    h *= 60;
    if (h < 0) h += 360;
  }
  return [h, max ? d / max : 0, max];
}

// Aproximação de Tanner Helland para temperatura de cor (Kelvin -> RGB)
export function kelvinToRgb(k) {
  const t = clamp(k, 1000, 40000) / 100;
  let r, g, b;
  if (t <= 66) {
    r = 255;
    g = 99.4708025861 * Math.log(t) - 161.1195681661;
    b = t <= 19 ? 0 : 138.5177312231 * Math.log(t - 10) - 305.0447927307;
  } else {
    r = 329.698727446 * Math.pow(t - 60, -0.1332047592);
    g = 288.1221695283 * Math.pow(t - 60, -0.0755148492);
    b = 255;
  }
  return [clamp(r, 0, 255), clamp(g, 0, 255), clamp(b, 0, 255)];
}

export function kelvinToHex(k) { return rgbToHex(...kelvinToRgb(k)); }

/** Cor visual aproximada de uma lâmpada a partir do estado. */
export function lampColor(dev) {
  const st = dev.state || {};
  if (st.color_mode === "rgb" && st.rgb && dev.capabilities.includes("rgb")) return st.rgb;
  if (st.color_mode === "hsv" && st.hue != null && dev.capabilities.includes("hsv")) {
    return rgbToHex(...hsvToRgb(st.hue, (st.saturation ?? 100) / 100, 1));
  }
  if (dev.capabilities.includes("color_temp") && st.color_temp) return kelvinToHex(st.color_temp);
  return kelvinToHex(2900);
}

export function readableOn(hex) {
  const [r, g, b] = hexToRgb(hex);
  return (0.299 * r + 0.587 * g + 0.114 * b) > 150 ? "#1a1308" : "#ffffff";
}
