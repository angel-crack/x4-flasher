// The Negentropix Systems family mark («El punto»): thick round strokes and one yellow dot, on the
// app's own colour. Here, the lines of a page that also spell an E. Same drawing as public/favicon.svg.
export function Logo({ size = 32 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 100 100" style={{ flexShrink: 0 }} aria-hidden>
      <rect width="100" height="100" rx="24" fill="#3D4B5F" />
      <g transform="translate(15 15) scale(.7)">
        <path d="M20 21H50M20 50H80M20 79H80" fill="none" stroke="#fff" strokeWidth="18" strokeLinecap="round" strokeLinejoin="round" />
        <circle cx="80" cy="21" r="11" fill="#FFC531" />
      </g>
    </svg>
  );
}
