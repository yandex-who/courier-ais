import { Progress } from "antd";

type SimpleBarProps = {
  label: string;
  value: number;
  max: number;
  color?: string;
  suffix?: string;
};

/** Простая столбчатая диаграмма на Progress из AntD — без тяжёлых библиотек. */
export function SimpleBar({
  label,
  value,
  max,
  color = "#000000",
  suffix = "",
}: SimpleBarProps) {
  const safeMax = Math.max(max, 1);
  const percent = Math.min(100, Math.round((value / safeMax) * 100));
  return (
    <div className="bar-row">
      <div className="bar-label">{label}</div>
      <div className="bar-progress">
        <Progress
          percent={value > 0 ? Math.max(percent, 2) : 0}
          showInfo={false}
          strokeColor={color}
          aria-label={`${label}: ${value}`}
        />
      </div>
      <div className="bar-value">
        {value}
        {suffix}
      </div>
    </div>
  );
}
