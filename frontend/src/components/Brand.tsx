import { useId } from "react";

// The ClipShift mark: a white "CS" monogram on an indigo -> violet -> pink gradient tile.
// Same geometry as installer/make_icons.py and the launch splash (64 x 64 grid) - change all together.
export const MARK_VIEWBOX = "0 0 64 64";
export const CS_C_PATH =
  "M19.76 44.94Q15.71 44.94 12.89 43.53Q10.06 42.13 8.6 39.25Q7.15 36.37 7.15 31.96" +
  "Q7.15 25.48 10.41 22.25Q13.67 19.03 19.76 19.03Q23.14 19.03 25.77 20.17Q28.39 21.32 " +
  "29.87 23.6Q31.34 25.88 31.34 29.27H24.97Q24.97 27.66 24.33 26.52Q23.69 25.37 22.54 24.75" +
  "Q21.4 24.13 19.76 24.13Q17.71 24.13 16.4 24.97Q15.09 25.8 14.47 27.37Q13.85 28.94 13.85 31.16" +
  "V32.8Q13.85 35.02 14.47 36.61Q15.09 38.2 16.38 39.02Q17.68 39.84 19.72 39.84Q21.47 39.84 " +
  "22.69 39.25Q23.91 38.67 24.55 37.52Q25.19 36.37 25.19 34.77H31.34Q31.34 38.16 29.9 40.42" +
  "Q28.47 42.68 25.86 43.81Q23.25 44.94 19.76 44.94Z";
export const CS_S_PATH =
  "M46.03 44.94Q43.66 44.94 41.58 44.52Q39.51 44.1 37.92 43.15Q36.34 42.2 35.43 40.66" +
  "Q34.51 39.11 34.51 36.85Q34.51 36.7 34.51 36.52Q34.51 36.34 34.55 36.23H40.86" +
  "Q40.86 36.34 40.84 36.5Q40.82 36.66 40.82 36.77Q40.82 37.94 41.42 38.65Q42.02 39.36 " +
  "43.12 39.67Q44.21 39.98 45.67 39.98Q46.47 39.98 47.16 39.91Q47.85 39.84 48.4 39.65" +
  "Q48.95 39.47 49.37 39.2Q49.78 38.92 49.98 38.54Q50.19 38.16 50.19 37.65Q50.19 36.81 " +
  "49.55 36.26Q48.91 35.72 47.83 35.35Q46.76 34.99 45.41 34.66Q44.06 34.33 42.6 33.97" +
  "Q41.15 33.6 39.8 33.06Q38.45 32.51 37.38 31.67Q36.3 30.83 35.66 29.58Q35.02 28.32 " +
  "35.02 26.53Q35.02 24.57 35.86 23.13Q36.7 21.69 38.18 20.78Q39.65 19.86 41.58 19.45" +
  "Q43.52 19.03 45.7 19.03Q47.85 19.03 49.73 19.46Q51.61 19.9 53.06 20.83Q54.52 21.76 " +
  "55.34 23.16Q56.16 24.57 56.2 26.53V26.97H49.93V26.72Q49.93 25.88 49.47 25.24Q49.02 24.6 " +
  "48.11 24.22Q47.2 23.84 45.85 23.84Q44.5 23.84 43.57 24.09Q42.64 24.35 42.15 24.82" +
  "Q41.66 25.29 41.66 25.95Q41.66 26.75 42.3 27.26Q42.93 27.77 44.03 28.14Q45.12 28.5 " +
  "46.47 28.81Q47.82 29.12 49.26 29.47Q50.7 29.81 52.04 30.34Q53.39 30.87 54.49 31.69" +
  "Q55.58 32.51 56.22 33.71Q56.85 34.92 56.85 36.63Q56.85 39.62 55.45 41.44Q54.05 43.26 " +
  "51.59 44.1Q49.13 44.94 46.03 44.94Z";
export const MARK_RX = 15;

// Gradient definitions, built per instance to avoid duplicate id conflicts. Colours are the
// theme's --mark-a/b/c/ink tokens (themes.css), so the logo never adds hard-coded colours.
export function GradientDefs({ id }: { id: string }) {
  return (
    <defs>
      <linearGradient id={`${id}-grad`} x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" style={{ stopColor: "var(--mark-a)" }} />
        <stop offset="50%" style={{ stopColor: "var(--mark-b)" }} />
        <stop offset="100%" style={{ stopColor: "var(--mark-c)" }} />
      </linearGradient>
      <linearGradient id={`${id}-gloss`} x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" style={{ stopColor: "var(--mark-ink)", stopOpacity: 0.26 }} />
        <stop offset="55%" style={{ stopColor: "var(--mark-ink)", stopOpacity: 0 }} />
      </linearGradient>
    </defs>
  );
}

/** Header / small uses: the gradient tile with the vector "CS" monogram. */
export function BrandMark({ size = 30 }: { size?: number }) {
  const id = useId().replace(/:/g, "");
  return (
    <svg width={size} height={size} viewBox={MARK_VIEWBOX} aria-hidden="true" className="brand-svg">
      <GradientDefs id={id} />
      <rect x="2" y="2" width="60" height="60" rx={MARK_RX} fill={`url(#${id}-grad)`} />
      <rect x="2" y="2" width="60" height="60" rx={MARK_RX} fill={`url(#${id}-gloss)`} />
      <rect x="2.5" y="2.5" width="59" height="59" rx={MARK_RX - 0.5} fill="none"
            stroke="var(--mark-ink)" strokeOpacity="0.18" />
      <path d={CS_C_PATH} fill="var(--mark-ink)" />
      <path d={CS_S_PATH} fill="var(--mark-ink)" />
    </svg>
  );
}

/** The welcome screen's mark (bigger, softly breathing when animated). */
export function BrandLogo({ animated = false, className }: { animated?: boolean; className?: string }) {
  const id = useId().replace(/:/g, "");
  return (
    <svg className={className} viewBox={MARK_VIEWBOX} aria-hidden="true">
      <GradientDefs id={id} />
      <rect x="2" y="2" width="60" height="60" rx={MARK_RX} fill={`url(#${id}-grad)`} />
      <rect x="2" y="2" width="60" height="60" rx={MARK_RX} fill={`url(#${id}-gloss)`} />
      <rect x="2.5" y="2.5" width="59" height="59" rx={MARK_RX - 0.5} fill="none"
            stroke="var(--mark-ink)" strokeOpacity="0.18" />
      <path d={CS_C_PATH} fill="var(--mark-ink)" />
      <path d={CS_S_PATH} fill="var(--mark-ink)" />
      {animated && (
        <animate
          attributeName="opacity"
          values="0.85;1;0.85"
          dur="3s"
          repeatCount="indefinite"
        />
      )}
    </svg>
  );
}
