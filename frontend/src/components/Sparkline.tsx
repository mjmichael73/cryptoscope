interface Props {
  values: number[];
  /** Direction of the row's return; colors the line when known. */
  positive?: boolean | null;
  width?: number;
  height?: number;
}

/** A compact inline price trend for one screener row. */
export default function Sparkline({
  values,
  positive,
  width = 96,
  height = 28,
}: Props) {
  if (values.length < 2) {
    return (
      <span
        aria-hidden="true"
        className="inline-block"
        style={{ width, height }}
      />
    );
  }

  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const points = values
    .map((value, index) => {
      const x = (index / (values.length - 1)) * (width - 2) + 1;
      const y = height - 1 - ((value - min) / span) * (height - 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  const stroke =
    positive === true ? "#4ade80" : positive === false ? "#f87171" : "#94a3b8";

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label="Price sparkline"
    >
      <polyline
        points={points}
        fill="none"
        stroke={stroke}
        strokeWidth={1.5}
        strokeLinejoin="round"
        strokeLinecap="round"
      />
    </svg>
  );
}
