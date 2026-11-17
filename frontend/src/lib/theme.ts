import { useEffect, useState } from "react";

const TOKENS = ["--accent", "--accent-2", "--series-scheduled", "--grid", "--text-muted", "--surface", "--border", "--text"] as const;
type Token = (typeof TOKENS)[number];
export type ChartColors = Record<Token, string>;

function read(): ChartColors {
  const style = getComputedStyle(document.documentElement);
  return Object.fromEntries(TOKENS.map((token) => [token, style.getPropertyValue(token).trim()])) as ChartColors;
}

// Recharts writes colours as SVG attributes, where CSS variables are not
// resolved, so read the current theme's values and follow light/dark changes.
export function useChartColors(): ChartColors {
  const [colors, setColors] = useState<ChartColors>(read);
  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const update = () => setColors(read());
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  return colors;
}
