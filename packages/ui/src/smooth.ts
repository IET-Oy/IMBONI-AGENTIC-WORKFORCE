type Point = readonly [x: number, y: number];

/** A smooth line through every point that never rises above or falls below its two neighbours, so it shows no value that isn't there. */
export function smooth(points: readonly Point[]) {
  if (points.length === 0) return "";
  const slope = points.slice(1).map(([x, y], i) => (y - points[i]![1]) / (x - points[i]![0]));
  const lean = points.map((_, i) => {
    const [before, after] = [slope[i - 1], slope[i]];
    if (before === undefined || after === undefined) return before ?? after ?? 0;
    return before * after <= 0 ? 0 : (2 * before * after) / (before + after);
  });
  const n = (value: number) => Number(value.toFixed(2));
  return points.reduce((path, [x, y], i) => {
    if (i === 0) return `M${n(x)},${n(y)}`;
    const [px, py] = points[i - 1]!;
    const third = (x - px) / 3;
    return `${path}C${n(px + third)},${n(py + lean[i - 1]! * third)} ${n(x - third)},${n(y - lean[i]! * third)} ${n(x)},${n(y)}`;
  }, "");
}
