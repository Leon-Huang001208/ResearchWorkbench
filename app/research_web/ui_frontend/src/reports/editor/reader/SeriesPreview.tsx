import { useEffect, useRef } from 'react';

export function SeriesPreview({ data }: { data: number[] }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const low = data.reduce((a, b) => Math.min(a, b), Infinity);
  const high = data.reduce((a, b) => Math.max(a, b), -Infinity);
  useEffect(() => {
    const element = canvas.current;
    const context = element?.getContext('2d');
    if (!element || !context) return;
    context.clearRect(0, 0, element.width, element.height);
    context.strokeStyle = getComputedStyle(element).color;
    context.lineWidth = 2;
    context.beginPath();
    data.forEach((value, index) => {
      const x = 4 + ((element.width - 8) * index) / (data.length - 1);
      const y =
        high === low
          ? element.height / 2
          : 4 + ((element.height - 8) * (high - value)) / (high - low);
      context.lineTo(x, y);
    });
    context.stroke();
  }, [data, high, low]);
  if (data.length < 2) return null;
  return (
    <div className="rwb-re-series-box rwb-stack-xs">
      <small className="rwb-mono-num">
        系列走势 · {data.length} 点 · 最低 {low} · 最高 {high}
      </small>
      <canvas ref={canvas} width={640} height={140} aria-label="当前图表系列走势" />
    </div>
  );
}
