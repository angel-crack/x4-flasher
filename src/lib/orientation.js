/** Ways to hold the reader. `value` = degrees it is turned clockwise from upright (same as the API's `rotation`). */
export const ORIENTATIONS = [
  { value: 0, label: 'Vertical' },
  { value: 270, label: 'Horizontal, girado a la izquierda' },
  { value: 90, label: 'Horizontal, girado a la derecha' },
  { value: 180, label: 'Vertical, boca abajo' },
];

export const PANEL_LONG = 800;
export const PANEL_SHORT = 480;
export const isWide = (rotation) => rotation === 90 || rotation === 270;
export const panelSize = (rotation) => (isWide(rotation) ? { w: PANEL_LONG, h: PANEL_SHORT } : { w: PANEL_SHORT, h: PANEL_LONG });
/** The grid turned as the reader is; `grid` is the upright one. */
export const turnedGrid = (grid, rotation) => (isWide(rotation) ? { ...grid, cols: grid.rows, rows: grid.cols } : grid);
/** Where the widgets start, in pixels: the reader's own band is at the panel's foot, wherever that ends up. */
export const gridOrigin = (grid, rotation) => {
  const band = PANEL_LONG - grid.rows * grid.cell;
  return { x: rotation === 90 ? band : 0, y: rotation === 180 ? band : 0 };
};

/** Groups of widgets that share rows (`y`,`h`) or columns (`x`,`w`), in order. */
function bands(widgets, at, len) {
  const out = [];
  for (const w of [...widgets].sort((a, b) => a[at] - b[at])) {
    const last = out[out.length - 1];
    if (last && w[at] < last.end) {
      last.items.push(w);
      last.end = Math.max(last.end, w[at] + w[len]);
    } else out.push({ start: w[at], end: w[at] + w[len], items: [w] });
  }
  return out;
}

/** Moves widgets from one box to another, stretching them. Edges are rounded, so neighbours stay neighbours. */
function fitBox(widgets, from, to, min) {
  const edge = (v, a, b, c, d) => c + Math.round(((v - a) * d) / b);
  return widgets.map((w) => {
    const x = edge(w.x, from.x, from.w, to.x, to.w);
    const y = edge(w.y, from.y, from.h, to.y, to.h);
    const wide = Math.max(edge(w.x + w.w, from.x, from.w, to.x, to.w) - x, min.w);
    const high = Math.max(edge(w.y + w.h, from.y, from.h, to.y, to.h) - y, min.h);
    return { ...w, x: Math.min(x, to.x + to.w - wide), y: Math.min(y, to.y + to.h - high), w: wide, h: high };
  });
}

/** Stacks groups in a column of the new panel, at their own height, squeezed only if they don't fit. */
function stack(groups, col, rows, from, min) {
  const total = groups.reduce((n, g) => n + g.h, 0);
  const k = Math.min(1, rows / total);
  let sum = 0;
  return groups.flatMap((g) => {
    const y = Math.round(sum * k);
    sum += g.h;
    return fitBox(g.items, { ...from(g), y: g.y, h: g.h }, { ...col, y, h: Math.round(sum * k) - y }, min);
  });
}

/**
 * Rearranges a design when the panel goes from upright to wide or back. Upright → wide splits
 * the rows in two columns; wide → upright puts the columns one under the other.
 */
export function reflow(widgets, grid, wide, min) {
  if (!widgets.length) return widgets;
  const from = turnedGrid(grid, wide ? 0 : 90);
  const to = turnedGrid(grid, wide ? 90 : 0);
  if (wide) {
    const rows = bands(widgets, 'y', 'h').map((b) => ({ items: b.items, y: b.start, h: b.end - b.start }));
    const tall = (l) => l.reduce((n, g) => n + g.h, 0);
    let cut = rows.length;
    for (let i = 1; i < rows.length; i++) {
      if (Math.max(tall(rows.slice(0, i)), tall(rows.slice(i))) < Math.max(tall(rows.slice(0, cut)), tall(rows.slice(cut)))) cut = i;
    }
    const all = () => ({ x: 0, w: from.cols });
    if (cut === rows.length) return stack(rows, { x: 0, w: to.cols }, to.rows, all, min);
    const half = to.cols / 2;
    return [...stack(rows.slice(0, cut), { x: 0, w: half }, to.rows, all, min), ...stack(rows.slice(cut), { x: half, w: half }, to.rows, all, min)];
  }
  const cols = bands(widgets, 'x', 'w').map((b) => {
    const y = Math.min(...b.items.map((w) => w.y));
    return { items: b.items, x: b.start, w: b.end - b.start, y, h: Math.max(...b.items.map((w) => w.y + w.h)) - y };
  });
  return stack(cols, { x: 0, w: to.cols }, to.rows, (g) => ({ x: g.x, w: g.w }), min);
}
