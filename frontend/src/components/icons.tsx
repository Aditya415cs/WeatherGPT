import type { JSX } from "react";

/* -------------------------------------------------------------------------- */
/*  Weather glyphs (inline SVG - no icon dependency)                          */
/* -------------------------------------------------------------------------- */

type WeatherCategory =
  | "clear"
  | "partly"
  | "cloudy"
  | "fog"
  | "drizzle"
  | "rain"
  | "snow"
  | "showers"
  | "thunder";

export function weatherCategory(
  code: number | null | undefined
): WeatherCategory {
  if (code === null || code === undefined) return "cloudy";
  if (code === 0) return "clear";
  if (code <= 2) return "partly";
  if (code === 3) return "cloudy";
  if (code === 45 || code === 48) return "fog";
  if (code >= 51 && code <= 57) return "drizzle";
  if (code >= 61 && code <= 67) return "rain";
  if (code >= 71 && code <= 77) return "snow";
  if (code >= 80 && code <= 82) return "showers";
  if (code >= 95) return "thunder";
  return "cloudy";
}

export interface WeatherIconProps {
  code: number | null | undefined;
  size?: number;
  /** Open-Meteo returns 1 for day and 0 for night. */
  isDay?: number | null;
  className?: string;
}

const SUN = "#FBBF24";
const CLOUD = "#BAE6FD";
const RAIN = "#38BDF8";
const BOLT = "#FDE047";
const SNOW = "#E0F2FE";
const FOG = "#94A3B8";

function Cloud({ x = 0, y = 0, scale = 1, fill = "none" }: {
  x?: number;
  y?: number;
  scale?: number;
  fill?: string;
}) {
  return (
    <path
      transform={`translate(${x} ${y}) scale(${scale})`}
      d="M20 44h25a9 9 0 0 0 1.2-17.9A13 13 0 0 0 20.6 24 11 11 0 0 0 20 44Z"
      fill={fill}
      stroke={CLOUD}
      strokeWidth={3.2}
      strokeLinejoin="round"
      strokeLinecap="round"
    />
  );
}

function SunCore({ cx = 32, cy = 32, r = 10 }: { cx?: number; cy?: number; r?: number }) {
  const rays: Array<[number, number, number, number]> = [
    [cx, cy - r - 4, cx, cy - r - 11],
    [cx, cy + r + 4, cx, cy + r + 11],
    [cx - r - 4, cy, cx - r - 11, cy],
    [cx + r + 4, cy, cx + r + 11, cy],
  ];
  const d = r * 0.7;
  const diag: Array<[number, number, number, number]> = [
    [cx - d - 4, cy - d - 4, cx - d - 8, cy - d - 8],
    [cx + d + 4, cy - d - 4, cx + d + 8, cy - d - 8],
    [cx - d - 4, cy + d + 4, cx - d - 8, cy + d + 8],
    [cx + d + 4, cy + d + 4, cx + d + 8, cy + d + 8],
  ];
  return (
    <g stroke={SUN} strokeWidth={3.4} strokeLinecap="round">
      <circle cx={cx} cy={cy} r={r} fill={SUN} fillOpacity={0.25} />
      {[...rays, ...diag].map(([x1, y1, x2, y2], i) => (
        <line key={i} x1={x1} y1={y1} x2={x2} y2={y2} />
      ))}
    </g>
  );
}

function Drops({ color = RAIN, xs = [23, 32, 41], y = 48, len = 8 }: {
  color?: string;
  xs?: number[];
  y?: number;
  len?: number;
}) {
  return (
    <g stroke={color} strokeWidth={3.2} strokeLinecap="round">
      {xs.map((x, i) => (
        <line key={i} x1={x} y1={y} x2={x - 2} y2={y + len} />
      ))}
    </g>
  );
}

export function WeatherIcon({
  code,
  size = 64,
  isDay,
  className,
}: WeatherIconProps): JSX.Element {
  const cat = weatherCategory(code);
  const night = isDay === 0;
  const common = {
    width: size,
    height: size,
    viewBox: "0 0 64 64",
    fill: "none" as const,
    className,
    role: "img" as const,
    "aria-hidden": true as const,
  };

  switch (cat) {
    case "clear":
      if (night) {
        return (
          <svg {...common}>
            <path
              d="M40 40a14 14 0 0 1-16-20 16 16 0 1 0 20 22 14 14 0 0 1-4-2Z"
              fill={SUN}
              fillOpacity={0.28}
              stroke={SUN}
              strokeWidth={3}
              strokeLinejoin="round"
            />
            <circle cx="46" cy="20" r="2" fill={SUN} />
            <circle cx="52" cy="30" r="1.6" fill={SUN} />
          </svg>
        );
      }
      return (
        <svg {...common}>
          <SunCore />
        </svg>
      );

    case "partly":
      return (
        <svg {...common}>
          <SunCore cx={25} cy={24} r={8} />
          <Cloud x={4} y={12} scale={0.92} fill="#0B1020" />
        </svg>
      );

    case "cloudy":
      return (
        <svg {...common}>
          <g opacity={0.55}>
            <Cloud x={10} y={2} scale={0.72} />
          </g>
          <Cloud x={2} y={10} scale={0.98} fill="#0B1020" />
        </svg>
      );

    case "fog":
      return (
        <svg {...common}>
          <Cloud x={4} y={2} scale={0.9} fill="#0B1020" />
          <g stroke={FOG} strokeWidth={3} strokeLinecap="round">
            <line x1="16" y1="46" x2="48" y2="46" />
            <line x1="20" y1="53" x2="52" y2="53" />
            <line x1="14" y1="60" x2="40" y2="60" />
          </g>
        </svg>
      );

    case "drizzle":
      return (
        <svg {...common}>
          <Cloud x={4} y={2} scale={0.9} fill="#0B1020" />
          <Drops xs={[25, 36]} y={45} len={6} />
        </svg>
      );

    case "rain":
    case "showers":
      return (
        <svg {...common}>
          <Cloud x={4} y={2} scale={0.9} fill="#0B1020" />
          <Drops xs={[23, 32, 41]} y={45} len={9} />
        </svg>
      );

    case "snow":
      return (
        <svg {...common}>
          <Cloud x={4} y={2} scale={0.9} fill="#0B1020" />
          <g stroke={SNOW} strokeWidth={2.4} strokeLinecap="round">
            {[22, 32, 42].map((x, i) => (
              <g key={i}>
                <line x1={x - 3} y1={50} x2={x + 3} y2={50} />
                <line x1={x} y1={47} x2={x} y2={53} />
                <line x1={x - 2} y1={48} x2={x + 2} y2={52} />
                <line x1={x + 2} y1={48} x2={x - 2} y2={52} />
              </g>
            ))}
          </g>
        </svg>
      );

    case "thunder":
      return (
        <svg {...common}>
          <Cloud x={4} y={0} scale={0.9} fill="#0B1020" />
          <path
            d="M31 40 22 53h7l-3 9 12-13h-7l4-9Z"
            fill={BOLT}
            stroke={BOLT}
            strokeWidth={1.5}
            strokeLinejoin="round"
          />
          <Drops xs={[38, 45]} y={49} len={5} />
        </svg>
      );

    default:
      return (
        <svg {...common}>
          <Cloud x={4} y={10} scale={0.98} fill="#0B1020" />
        </svg>
      );
  }
}

/* -------------------------------------------------------------------------- */
/*  UI icons                                                                  */
/* -------------------------------------------------------------------------- */

export interface IconProps {
  size?: number;
  className?: string;
}

function base(size: number, className?: string) {
  return {
    width: size,
    height: size,
    viewBox: "0 0 24 24",
    fill: "none" as const,
    stroke: "currentColor" as const,
    strokeWidth: 1.9,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    className,
    "aria-hidden": true as const,
  };
}

export function SearchIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <circle cx="11" cy="11" r="7" />
      <line x1="16.5" y1="16.5" x2="21" y2="21" />
    </svg>
  );
}

export function MapPinIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M12 21s7-6.2 7-11a7 7 0 1 0-14 0c0 4.8 7 11 7 11Z" />
      <circle cx="12" cy="10" r="2.5" />
    </svg>
  );
}

export function DropletIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M12 3s6 6.4 6 10.5A6 6 0 0 1 6 13.5C6 9.4 12 3 12 3Z" />
    </svg>
  );
}

export function WindIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M3 8h11a3 3 0 1 0-3-3" />
      <path d="M3 12h15a3 3 0 1 1-3 3" />
      <path d="M3 16h8" />
    </svg>
  );
}

export function EyeIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M2 12s3.6-6 10-6 10 6 10 6-3.6 6-10 6-10-6-10-6Z" />
      <circle cx="12" cy="12" r="2.6" />
    </svg>
  );
}

export function SunIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
    </svg>
  );
}

export function SunriseIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M12 3v4M5.6 10.6 7 12M18.4 10.6 17 12M2 18h20M4 14a8 8 0 0 1 16 0" />
      <path d="M8 22h8" />
    </svg>
  );
}

export function SunsetIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M12 9V5M5.6 10.6 7 12M18.4 10.6 17 12M2 18h20M4 14a8 8 0 0 1 16 0" />
      <path d="m9 21 3 2 3-2" />
    </svg>
  );
}

export function ThermometerIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M14 14.8V5a2 2 0 1 0-4 0v9.8a4 4 0 1 0 4 0Z" />
    </svg>
  );
}

export function SparklesIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M12 3 13.6 8.4 19 10 13.6 11.6 12 17 10.4 11.6 5 10l5.4-1.6L12 3Z" />
      <path d="M18 15l.7 2.1 2.1.7-2.1.7L18 20.6l-.7-2.1-2.1-.7 2.1-.7L18 15Z" />
    </svg>
  );
}

export function SendIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M22 2 11 13" />
      <path d="M22 2 15 22l-4-9-9-4 20-7Z" />
    </svg>
  );
}

export function DashboardIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <rect x="3" y="3" width="7" height="9" rx="1.5" />
      <rect x="14" y="3" width="7" height="5" rx="1.5" />
      <rect x="14" y="11" width="7" height="10" rx="1.5" />
      <rect x="3" y="15" width="7" height="6" rx="1.5" />
    </svg>
  );
}

export function ChatIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M21 12a8 8 0 0 1-11.6 7.1L4 21l1.9-5.4A8 8 0 1 1 21 12Z" />
      <path d="M8.5 11h.01M12 11h.01M15.5 11h.01" />
    </svg>
  );
}

export function AlertIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M12 3 2 20h20L12 3Z" />
      <path d="M12 9v5M12 17h.01" />
    </svg>
  );
}

export function RefreshIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M21 12a9 9 0 1 1-3-6.7" />
      <path d="M21 4v5h-5" />
    </svg>
  );
}

export function LeafIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M20 4c0 9-5.5 15-12 15H4c0-8 5.5-15 12-15h4Z" />
      <path d="M4 20c2.5-4.5 6-7.5 11-9" />
    </svg>
  );
}

export function PlaneIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5Z" />
    </svg>
  );
}

export function CarIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M4 16V11l2-5h12l2 5v5" />
      <path d="M3 16h18v3H3z" />
      <path d="M6.5 19v2M17.5 19v2" />
      <circle cx="7.5" cy="16" r="1.4" />
      <circle cx="16.5" cy="16" r="1.4" />
      <path d="M4 11h16" />
    </svg>
  );
}

export function RouteIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <circle cx="5" cy="18" r="2.5" />
      <circle cx="19" cy="6" r="2.5" />
      <path d="M7.5 18h3.2a3 3 0 0 0 0-6h2.6a3 3 0 0 0 0-6h3.2" />
    </svg>
  );
}

export function TrophyIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0V4Z" />
      <path d="M7 5H4v2a4 4 0 0 0 4 4M17 5h3v2a4 4 0 0 1-4 4" />
    </svg>
  );
}

export function ShieldIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="M12 3 4.5 6v5.5c0 4.5 3.2 8.1 7.5 9.5 4.3-1.4 7.5-5 7.5-9.5V6L12 3Z" />
      <path d="m9 12 2 2 4-4" />
    </svg>
  );
}

export function CheckIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <path d="m4 12.5 5 5L20 6.5" />
    </svg>
  );
}

export function InfoIcon({ size = 18, className }: IconProps) {
  return (
    <svg {...base(size, className)}>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 11v6M12 7.5h.01" />
    </svg>
  );
}

export function CloudLogo({ size = 28, className }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      className={className}
      aria-hidden={true}
    >
      <path
        d="M18 46h28a11 11 0 0 0 1.4-21.9A15 15 0 0 0 19.4 21 12 12 0 0 0 18 46Z"
        fill="url(#logoGrad)"
        stroke="#BAE6FD"
        strokeWidth={2.5}
        strokeLinejoin="round"
      />
      <defs>
        <linearGradient id="logoGrad" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#38BDF8" stopOpacity="0.9" />
          <stop offset="100%" stopColor="#22D3EE" stopOpacity="0.65" />
        </linearGradient>
      </defs>
    </svg>
  );
}
