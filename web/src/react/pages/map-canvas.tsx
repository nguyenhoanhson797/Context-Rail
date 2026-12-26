/* The canvas view of the project map. It draws the tree the engine's `map`
   read resolved: placement, markers and rollups arrive ready, the canvas lays
   them out top to bottom. A node with no parent of its own (a spec) is shown
   as a chip under the node that references it, so the tree stays one tree.
   Dropping a node on another proposes a branch move; the page confirms it and
   the engine decides (`link --replace`). */
import { memo, useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from 'react';
import {
  Background,
  BackgroundVariant,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Panel,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useNodesInitialized,
  useNodesState,
  useReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { ChevronDown, GitBranch, Maximize2, Minimize2, Target } from '../icons';
import { cn } from '../ui';
import { LoopFlowNode, type LoopNodeType } from './loop-node';
import { NodeGlyph, nodeColorClass } from './node-glyph';
import { requirementText, type CanvasConfig } from './operating';
import {
  MARKER_LABEL,
  isWaiting,
  stepName,
  stepText,
  type LoopLane,
  type MapNode,
  type ReferenceEdge,
} from './map';

/* The tree reads top to bottom: a level is a row, siblings flow left to right
   in columns, and a parent sits centered over the span of its shown children.
   A row of children wraps at CHILD_SLOTS columns so a wide branch does not
   become one endless strip. */
const SLOT = 292;
const GAP_X = 40;
const GAP_Y = 52;
const WIDTH = 252;
const CARD_BASE = 92;
const ROW_EXTRA = 26;
const CARD_H = 100;
const CHILD_SLOTS = 7;
const ROOT_SLOTS = 12;

const CHIP_TOP = 8;
const CHIP_H = 26;
const CHIPS_PER_ROW = 2;
const CHIPS_MAX = 6;

const LOOP_WIDTH = 300;
const LOOP_HEIGHT = 156;
const LOOP_GAP = 24;
const LOOP_Y = -190;
const FRAME_GAP = 620;

export interface MapCanvasProps {
  nodes: MapNode[];
  roots: string[];
  kids: Map<string, MapNode[]>;
  opened: Set<string>;
  visible: Set<string> | null;
  hits: Set<string>;
  changed: Set<string>;
  needs: Map<string, string[]>;
  loops: Map<string, LoopLane>;
  doneLoops: Map<string, LoopLane>;
  referenceEdges: ReferenceEdge[];
  canvas: CanvasConfig;
  icons: Record<string, string>;
  colors: Record<string, string>;
  selected: string;
  expandedLoop: string;
  theme: 'light' | 'dark' | 'system';
  canMove: boolean;
  selectLoop: (slug: string) => void;
  approve: (lane: LoopLane) => void;
  openDoc: (id: string) => void;
  toggle: (slug: string) => void;
  propose: (src: string, dst: string) => void;
}

interface ChipData {
  slug: string;
  label: string;
  title: string;
  category: string;
  icon: string;
  color: string;
  hit: boolean;
}

interface CardData extends Record<string, unknown> {
  node: MapNode;
  icon: string;
  color: string;
  markers: string[];
  loops: LoopLane[];
  doneLoops: LoopLane[];
  children: number;
  open: boolean;
  hit: boolean;
  chips: ChipData[];
  chipsOpen: boolean;
  toggleChips: (slug: string) => void;
  toggle: (slug: string) => void;
  openDoc: (id: string) => void;
}

type CardNode = Node<CardData, 'rail'>;
type CanvasNode = CardNode | LoopNodeType;

export default function MapCanvas(props: MapCanvasProps) {
  return (
    <ReactFlowProvider>
      <Canvas {...props} />
    </ReactFlowProvider>
  );
}

const Card = memo(function Card({ data, selected }: NodeProps<CardNode>) {
  const { node, icon, color, markers, loops, doneLoops, children, open, hit, chips, chipsOpen, toggleChips, toggle, openDoc } = data;
  const visibleChips = chipsOpen ? chips : chips.slice(0, CHIPS_MAX);
  const hiddenChips = chips.length - visibleChips.length;
  const share = node.rollup?.total ? Math.round((node.rollup.complete / node.rollup.total) * 100) : 0;
  const waiting = loops.some(isWaiting);
  const openGates = node.gateRequirements.filter((entry) => !entry.satisfied);
  const referenceTitle = node.references
    .map(
      (reference) =>
        `${reference.slug} (${reference.preset || 'item'} ${reference.status}${reference.origin !== 'self' ? ` via ${reference.origin}` : ''}${reference.readable ? '' : ' - unreadable'})`,
    )
    .join('\n');
  const gateTitle = node.gateRequirements
    .map(
      (entry) =>
        `${entry.status}: ${entry.satisfied ? 'satisfied' : entry.reasons[0] ?? (entry.requirements.map(requirementText).join('; ') || 'waiting')}`,
    )
    .join('\n');
  const staleTitle = node.staleness.changes.map((change) => `${change.slug}: ${change.reason}`).join('\n');
  const hasIndicators =
    node.references.length > 0 ||
    node.gateRequirements.length > 0 ||
    node.staleness.stale ||
    node.staleness.state === 'fresh';
  return (
    <div
      className={cn(
        'rc-card',
        `cat-${node.category}`,
        nodeColorClass(color),
        markers.includes('focus') && 'focused',
        markers.includes('path') && 'on-path',
        hit && 'hit',
        waiting && 'waiting',
        selected && 'selected',
      )}
    >
      <Handle type="target" position={Position.Top} id="in" isConnectable={false} />
      <Handle type="source" position={Position.Bottom} id="out" isConnectable={false} />
      <Handle type="target" position={Position.Left} id="dep-in" isConnectable={false} />
      <Handle type="source" position={Position.Right} id="dep-out" isConnectable={false} />
      <div className="rc-top">
        <span className="rc-node">
          <NodeGlyph icon={icon} color={color} size={13} />
          <span className="rc-kind">{node.label}</span>
        </span>
        {node.status ? <span className={cn('rm-status', `cat-${node.category}`)}>{node.status}</span> : null}
      </div>
      <div className="rc-title" title={`${node.title} (${node.slug})`}>{node.title}</div>
      {hasIndicators ? (
        <div className="rc-indicators">
          {node.references.length ? (
            <span className="rc-ind refs" title={referenceTitle}>
              {`${node.references.length} ref${node.references.length === 1 ? '' : 's'}`}
            </span>
          ) : null}
          {node.gateRequirements.length ? (
            <span className={cn('rc-ind gate', openGates.length ? 'open' : 'ok')} title={gateTitle}>
              {openGates.length
                ? `${openGates.length}/${node.gateRequirements.length} gates open`
                : `${node.gateRequirements.length} gate${node.gateRequirements.length === 1 ? '' : 's'} ok`}
            </span>
          ) : null}
          {node.staleness.stale ? (
            <span className="rc-ind stale" title={staleTitle}>
              {`stale ${node.staleness.changes.length}`}
            </span>
          ) : node.staleness.state === 'fresh' ? (
            <span className="rc-ind fresh" title="References unchanged since the last gate">
              fresh
            </span>
          ) : null}
        </div>
      ) : null}
      {loops.length ? (
        <div className="rc-loops">
          {loops.map((lane) => (
            <span
              className={cn('rc-loop', isWaiting(lane) && 'waiting')}
              key={lane.slug}
              title={`${lane.title} · ${stepText(lane)} · ${lane.stepsMet}/${lane.stepsTotal} steps met${lane.step && !lane.step.met && lane.step.missing[0] ? ` · ${lane.step.missing[0]}` : ''}`}
            >
              <b>{lane.step ? `${lane.step.index}/${lane.step.total} ${stepName(lane)}` : lane.complete ? 'complete' : lane.state}</b>
              {lane.step ? <em>{lane.step.met ? 'met' : lane.step.kind === 'human' ? 'needs you' : 'open'}</em> : null}
              {lane.assignee ? <em>@{lane.assignee}</em> : null}
            </span>
          ))}
        </div>
      ) : null}
      {doneLoops.length ? (
        <div className="rc-loops">
          {doneLoops.map((lane) => (
            <button
              type="button"
              className="rc-loop done nodrag nopan"
              key={lane.slug}
              title={`${lane.title} - loop ${lane.state}, ${lane.stepsMet}/${lane.stepsTotal} steps met. Open the loop.`}
              onClick={(event: MouseEvent) => {
                event.stopPropagation();
                openDoc(lane.slug);
              }}
            >
              <b>{`Loop ${lane.state}`}</b>
              {lane.complete && lane.stepsTotal ? <em>{`${lane.stepsMet}/${lane.stepsTotal}`}</em> : null}
            </button>
          ))}
        </div>
      ) : null}
      <div className="rc-foot">
        {markers.filter((marker) => marker !== 'path').map((marker) => (
          <span className={cn('rm-mark', `mark-${marker}`)} key={marker}>
            {marker === 'focus' ? <Target size={10} aria-hidden="true" /> : null}
            {MARKER_LABEL[marker] ?? marker}
          </span>
        ))}
        <span className="ra-spacer" />
        {node.attachments ? (
          <span className="rc-artifacts" title={`${node.attachments} attached note(s), check(s) and record(s)`}>
            {`${node.attachments} attached`}
          </span>
        ) : null}
        {node.rollup ? (
          <span className="rc-roll" title={`${share}% complete`}>
            <b>{node.rollup.complete}</b>/{node.rollup.total}
            <span className="rm-meter"><i style={{ width: `${share}%` }} /></span>
          </span>
        ) : null}
        {children ? (
          <button
            type="button"
            className={cn('rc-fold nodrag', open && 'on')}
            aria-expanded={open}
            aria-label={`${open ? 'Fold' : 'Unfold'} ${node.title}`}
            onClick={(event: MouseEvent) => {
              event.stopPropagation();
              toggle(node.slug);
            }}
          >
            {open ? null : <span>{`+${node.below}`}</span>}
            <ChevronDown size={12} aria-hidden="true" />
          </button>
        ) : null}
      </div>
      {chips.length ? (
        <div className="rc-chips">
          {visibleChips.map((chip) => (
            <button
              type="button"
              key={chip.slug}
              className={cn('rc-chip', `cat-${chip.category}`, nodeColorClass(chip.color), chip.hit && 'hit')}
              title={`${chip.label}: ${chip.title} (${chip.slug})`}
              onClick={(event: MouseEvent) => {
                event.stopPropagation();
                openDoc(chip.slug);
              }}
            >
              <span className="rc-chip-kind">
                <NodeGlyph icon={chip.icon} color={chip.color} size={11} />
                <span className="trunc">{chip.label}</span>
              </span>
              <span className="rc-chip-title">{chip.title}</span>
            </button>
          ))}
          {hiddenChips > 0 ? (
            <button
              type="button"
              className="rc-chip rc-chip-more nodrag"
              aria-expanded={false}
              title={`Show ${hiddenChips} more spec${hiddenChips === 1 ? '' : 's'}`}
              onClick={(event: MouseEvent) => {
                event.stopPropagation();
                toggleChips(node.slug);
              }}
            >
              {`+${hiddenChips} more`}
            </button>
          ) : chipsOpen && chips.length > CHIPS_MAX ? (
            <button
              type="button"
              className="rc-chip rc-chip-more nodrag"
              aria-expanded
              title="Show fewer specs"
              onClick={(event: MouseEvent) => {
                event.stopPropagation();
                toggleChips(node.slug);
              }}
            >
              Show fewer
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
});

const NODE_TYPES = { rail: Card, loop: LoopFlowNode };

interface Block {
  w: number;
  h: number;
  nx: number;
  slots: number;
  items: { id: string; x: number; y: number }[];
}

function chipHeight(count: number, open: boolean): number {
  const shown = open ? count : Math.min(count, CHIPS_MAX);
  const more = count > CHIPS_MAX && !open ? 1 : count > CHIPS_MAX && open ? 1 : 0;
  const cells = shown + more;
  return cells ? CHIP_TOP + Math.ceil(cells / CHIPS_PER_ROW) * CHIP_H : 0;
}

function cardHeight(node: MapNode, chips: number, chipsOpen: boolean): number {
  const indicators =
    node.references.length > 0 ||
    node.gateRequirements.length > 0 ||
    node.staleness.stale ||
    node.staleness.state === 'fresh';
  const loops = node.loops.length > 0 || node.loopsDone.length > 0;
  return CARD_BASE + (indicators ? ROW_EXTRA : 0) + (loops ? ROW_EXTRA : 0) + chipHeight(chips, chipsOpen);
}

interface Placement {
  cards: Map<string, { x: number; y: number }>;
  loops: Map<string, { x: number; y: number }>;
}

/* Tidy top-down tree: each block is a subtree with its node on top and its
   children (shown children, anchored loops) wrapped into rows below. A block
   reports its own width, height and the x of its node so the parent can
   center over the span of its first and last child. */
function layout(
  roots: string[],
  kids: Map<string, MapNode[]>,
  keep: (slug: string) => boolean,
  isOpen: (slug: string) => boolean,
  loopsAt: Map<string, string[]>,
  attached: Map<string, string[]>,
  bySlug: Map<string, MapNode>,
  measured: Map<string, number>,
  openChips: Set<string>,
): Placement {
  const placed = new Set<string>();
  const items: { id: string; x: number; y: number }[] = [];

  const wrap = (blocks: Block[], slots: number): Block[][] => {
    const rows: Block[][] = [];
    let row: Block[] = [];
    let used = 0;
    for (const block of blocks) {
      if (row.length && used + block.slots > slots) {
        rows.push(row);
        row = [];
        used = 0;
      }
      row.push(block);
      used += block.slots;
    }
    if (row.length) rows.push(row);
    return rows;
  };

  const rowWidth = (row: Block[]): number => row.reduce((sum, block) => sum + block.w, 0) + GAP_X * (row.length - 1);

  const place = (slug: string): Block => {
    placed.add(slug);
    const node = bySlug.get(slug)!;
    const chipCount = attached.get(slug)?.length ?? 0;
    const height = measured.get(slug) ?? cardHeight(node, chipCount, openChips.has(slug));
    const blocks: Block[] = [];
    if (isOpen(slug)) {
      for (const child of kids.get(slug) ?? []) {
        if (!keep(child.slug) || placed.has(child.slug)) continue;
        blocks.push(place(child.slug));
      }
    }
    for (const id of loopsAt.get(slug) ?? []) {
      blocks.push({
        w: LOOP_WIDTH,
        h: LOOP_HEIGHT,
        nx: LOOP_WIDTH / 2,
        slots: Math.ceil(LOOP_WIDTH / SLOT),
        items: [{ id, x: 0, y: 0 }],
      });
    }
    if (!blocks.length) {
      return { w: WIDTH, h: height, nx: WIDTH / 2, slots: 1, items: [{ id: slug, x: 0, y: 0 }] };
    }
    const rows = wrap(blocks, CHILD_SLOTS);
    const width = Math.max(WIDTH, ...rows.map(rowWidth));
    let y = height + GAP_Y;
    const placedRows: { block: Block; ox: number; oy: number }[] = [];
    for (const row of rows) {
      let ox = (width - rowWidth(row)) / 2;
      let rowHeight = 0;
      for (const block of row) {
        placedRows.push({ block, ox, oy: y });
        ox += block.w + GAP_X;
        rowHeight = Math.max(rowHeight, block.h);
      }
      y += rowHeight + GAP_Y;
    }
    const first = placedRows[0];
    const last = placedRows[placedRows.length - 1];
    const nx = (first.ox + first.block.nx + last.ox + last.block.nx) / 2;
    const own: Block = {
      w: Math.max(width, nx + WIDTH / 2),
      h: y - GAP_Y,
      nx,
      slots: Math.max(1, Math.ceil(Math.max(width, nx + WIDTH / 2) / SLOT)),
      items: [{ id: slug, x: nx - WIDTH / 2, y: 0 }],
    };
    for (const { block, ox, oy } of placedRows) {
      for (const item of block.items) {
        own.items.push({ id: item.id, x: ox + item.x, y: oy + item.y });
      }
    }
    return own;
  };

  const blocks = roots.filter((root) => keep(root) && bySlug.has(root) && !placed.has(root)).map(place);
  const rows = wrap(blocks, ROOT_SLOTS);
  const width = Math.max(WIDTH, ...rows.map(rowWidth));
  let y = 0;
  for (const row of rows) {
    let ox = (width - rowWidth(row)) / 2;
    let rowHeight = 0;
    for (const block of row) {
      for (const item of block.items) items.push({ id: item.id, x: ox + item.x, y: y + item.y });
      ox += block.w + GAP_X;
      rowHeight = Math.max(rowHeight, block.h);
    }
    y += rowHeight + GAP_Y;
  }

  const cards = new Map<string, { x: number; y: number }>();
  const loops = new Map<string, { x: number; y: number }>();
  for (const item of items) {
    if (item.id.startsWith('loop:')) loops.set(item.id, { x: item.x, y: item.y });
    else cards.set(item.id, { x: item.x, y: item.y });
  }
  return { cards, loops };
}

function Canvas({
  nodes,
  roots,
  kids,
  opened,
  visible,
  hits,
  changed,
  needs,
  loops,
  doneLoops,
  referenceEdges,
  canvas,
  icons,
  colors,
  selected,
  expandedLoop,
  theme,
  canMove,
  selectLoop,
  approve,
  openDoc,
  toggle,
  propose,
}: MapCanvasProps) {
  const flow = useReactFlow<CanvasNode, Edge>();
  const initialized = useNodesInitialized();
  const [links, setLinks] = useState(false);
  const [showChips, setShowChips] = useState(true);
  const [openChips, setOpenChips] = useState<Set<string>>(() => new Set());
  const toggleChips = useCallback((slug: string) => {
    setOpenChips((current) => {
      const next = new Set(current);
      if (next.has(slug)) next.delete(slug);
      else next.add(slug);
      return next;
    });
  }, []);
  const [maxed, setMaxed] = useState(false);
  const [hovered, setHovered] = useState('');
  const canvasRef = useRef<HTMLDivElement>(null);
  const [moved, setMoved] = useState<Map<string, { x: number; y: number }>>(() => new Map());
  const fromCanvas = useRef(false);
  const target = useRef('');

  const bySlug = useMemo(() => new Map(nodes.map((node) => [node.slug, node])), [nodes]);
  const showLoops = canvas.showLoops;
  const showReferences = canvas.showReferences;
  const lanes = useMemo(
    () => (showLoops ? [...loops.values()].filter((lane) => lane.tasks.length > 0) : []),
    [loops, showLoops],
  );
  /* A live loop replaces its member tasks in the general picture: the loop
     node is their one container, and the frame shows their cards when open. */
  const hidden = useMemo(
    () => new Set(lanes.flatMap((lane) => lane.tasks.map((task) => task.slug))),
    [lanes],
  );
  const keep = useCallback(
    (slug: string) => (!visible || visible.has(slug)) && !hidden.has(slug),
    [visible, hidden],
  );
  const isOpen = useCallback((slug: string) => !!visible || opened.has(slug), [visible, opened]);

  /* Every node the tree actually draws: reachable from a root through kept,
     open nodes. The chip placement and the loop anchors both read it. */
  const shown = useMemo(() => {
    const out = new Set<string>();
    const visit = (slug: string) => {
      if (out.has(slug) || !keep(slug) || !bySlug.has(slug)) return;
      out.add(slug);
      if (isOpen(slug)) for (const child of kids.get(slug) ?? []) visit(child.slug);
    };
    for (const root of roots) visit(root);
    for (const node of nodes) if (!node.parent) visit(node.slug);
    return out;
  }, [roots, nodes, kids, keep, isOpen, bySlug]);

  /* A spec has no part_of parent of its own: it is shown as a chip under the
     node that references it (the deepest shown referencer or its nearest
     shown container). A spec nothing references stays a root card. */
  const chipPlacement = useMemo(() => {
    const hasChild = (slug: string) => (kids.get(slug) ?? []).some((child) => keep(child.slug));
    const anchorOf = (slug: string): string => {
      let current: string | null | undefined = slug;
      const seen = new Set<string>();
      while (current && !seen.has(current)) {
        seen.add(current);
        const node = bySlug.get(current);
        if (!node) return '';
        if (keep(node.slug) && shown.has(node.slug) && hasChild(node.slug)) return node.slug;
        current = node.parent;
      }
      return '';
    };
    const best = new Map<string, { anchor: string; depth: number }>();
    for (const edge of referenceEdges) {
      const dst = bySlug.get(edge.dst);
      const src = bySlug.get(edge.src);
      if (!dst || !src || dst.slug === src.slug) continue;
      if (!keep(dst.slug) || !shown.has(dst.slug) || hasChild(dst.slug)) continue;
      if (dst.parent && shown.has(dst.parent)) continue;
      const anchor = anchorOf(src.slug);
      if (!anchor) continue;
      const depth = bySlug.get(anchor)!.depth;
      const previous = best.get(dst.slug);
      if (!previous || depth > previous.depth) best.set(dst.slug, { anchor, depth });
    }
    const at = new Map<string, string[]>();
    const order = new Map(nodes.map((node, index) => [node.slug, index]));
    const slugs = [...best.keys()].sort((a, b) => (order.get(a) ?? 0) - (order.get(b) ?? 0));
    for (const slug of slugs) {
      const anchor = best.get(slug)!.anchor;
      at.set(anchor, [...(at.get(anchor) ?? []), slug]);
    }
    return { at, chips: new Set(best.keys()) };
  }, [referenceEdges, bySlug, kids, keep, shown, nodes]);

  const loopAnchors = useMemo(() => {
    const at = new Map<string, string[]>();
    const anchored = new Set<string>();
    for (const lane of lanes) {
      const parents = new Set(
        lane.tasks
          .map((task) => bySlug.get(task.slug)?.parent)
          .filter((parent): parent is string => !!parent),
      );
      if (parents.size !== 1) continue;
      let current: string | null | undefined = [...parents][0];
      const seen = new Set<string>();
      let anchor = '';
      while (current && !seen.has(current)) {
        seen.add(current);
        if (keep(current) && shown.has(current)) {
          anchor = current;
          break;
        }
        current = bySlug.get(current)?.parent ?? null;
      }
      if (!anchor) continue;
      const id = `loop:${lane.slug}`;
      at.set(anchor, [...(at.get(anchor) ?? []), id]);
      anchored.add(lane.slug);
    }
    return { at, anchored };
  }, [lanes, bySlug, keep, shown]);

  const rootList = useMemo(() => {
    const list = [...roots];
    const seen = new Set(list);
    for (const node of nodes) {
      if (node.parent || seen.has(node.slug)) continue;
      seen.add(node.slug);
      list.push(node.slug);
    }
    const specs = new Set(canvas.layers.flatMap((layer) => layer.presets));
    const kept = list.filter((root) => keep(root) && shown.has(root) && !chipPlacement.chips.has(root));
    /* A spec that nothing references stays a root, but sits after the real
       tree so it never competes with the goal for the top row. */
    return kept.sort((a, b) => {
      const sa = bySlug.get(a)?.preset;
      const sb = bySlug.get(b)?.preset;
      const aSpec = !!sa && specs.has(sa) && !(kids.get(a) ?? []).length;
      const bSpec = !!sb && specs.has(sb) && !(kids.get(b) ?? []).length;
      return Number(aSpec) - Number(bSpec);
    });
  }, [roots, nodes, keep, shown, chipPlacement, canvas, bySlug, kids]);

  const attached = useMemo(
    () => (showChips ? chipPlacement.at : new Map<string, string[]>()),
    [showChips, chipPlacement],
  );
  const [heights, setHeights] = useState<Map<string, number>>(() => new Map());
  const placement = useMemo(
    () => layout(rootList, kids, keep, isOpen, loopAnchors.at, attached, bySlug, heights, openChips),
    [rootList, kids, keep, isOpen, loopAnchors, attached, bySlug, heights, openChips],
  );
  const positions = placement.cards;
  const displayPositions = useMemo(() => {
    if (!moved.size) return positions;
    const placed = new Map(positions);
    for (const [id, position] of moved) {
      if (placed.has(id)) placed.set(id, position);
    }
    return placed;
  }, [positions, moved]);

  const loopPositions = useMemo(() => {
    const placed = new Map<string, { x: number; y: number }>();
    const treeTop = placement.cards.size
      ? Math.min(...[...placement.cards.values()].map((position) => position.y))
      : 0;
    let fallback = 0;
    for (const lane of lanes) {
      const id = `loop:${lane.slug}`;
      if (moved.has(id)) {
        placed.set(id, moved.get(id)!);
      } else if (lane.slug === expandedLoop) {
        const slot = placement.loops.get(id);
        placed.set(id, { x: slot?.x ?? 0, y: treeTop - FRAME_GAP });
      } else if (placement.loops.has(id)) {
        placed.set(id, placement.loops.get(id)!);
      } else {
        placed.set(id, { x: fallback, y: LOOP_Y });
        fallback += LOOP_WIDTH + LOOP_GAP;
      }
    }
    return placed;
  }, [lanes, expandedLoop, placement, moved]);

  const placedChips = useMemo(() => {
    const anchors = new Map<string, string>();
    for (const [anchor, chips] of chipPlacement.at) for (const chip of chips) anchors.set(chip, anchor);
    return anchors;
  }, [chipPlacement]);

  /* A selected node keeps the highlight; hover only applies while nothing is
     selected. A selected spec chip highlights the card that holds it, since
     the chip lives inside it; a selected card always highlights itself. */
  const active = useMemo(() => {
    const onCanvas = (id: string) => positions.has(id) || loopPositions.has(id);
    if (selected) {
      if (onCanvas(selected)) return selected;
      const anchor = placedChips.get(selected);
      if (anchor && positions.has(anchor)) return anchor;
      return '';
    }
    if (hovered && onCanvas(hovered)) return hovered;
    return '';
  }, [hovered, selected, positions, loopPositions, placedChips]);

  /* The active node stays lit with the one parent that holds it, every
     descendant at any depth, and every node tied to it by a reference edge.
     Loops anchored to a lit node stay lit with it. */
  const highlight = useMemo(() => {
    const lit = new Set<string>();
    if (!active) return { active: '', lit, on: false };
    lit.add(active);
    if (active.startsWith('loop:')) {
      for (const [anchor, ids] of loopAnchors.at) if (ids.includes(active)) lit.add(anchor);
    } else {
      const node = bySlug.get(active);
      if (node) {
        if (node.parent && positions.has(node.parent)) lit.add(node.parent);
        for (const edge of referenceEdges) {
          if (edge.src === active) lit.add(edge.dst);
          if (edge.dst === active) lit.add(edge.src);
        }
        for (const parent of node.also) lit.add(parent);
        for (const other of nodes) if (other.also.includes(active)) lit.add(other.slug);
        const stack = [active];
        const seen = new Set<string>([active]);
        while (stack.length) {
          for (const child of kids.get(stack.pop()!) ?? []) {
            if (seen.has(child.slug)) continue;
            seen.add(child.slug);
            lit.add(child.slug);
            stack.push(child.slug);
          }
        }
      }
    }
    for (const [anchor, ids] of loopAnchors.at) {
      if (lit.has(anchor)) for (const id of ids) lit.add(id);
    }
    for (const id of [...lit]) {
      if (!positions.has(id) && !loopPositions.has(id)) lit.delete(id);
    }
    return { active, lit, on: true };
  }, [active, positions, loopPositions, kids, bySlug, referenceEdges, loopAnchors, nodes]);

  const laidOut = useMemo<CanvasNode[]>(() => {
    const tree: CardNode[] = [...displayPositions].map(([slug, position]) => {
      const node = bySlug.get(slug)!;
      const children = (kids.get(slug) ?? []).filter((child) => keep(child.slug)).length;
      const chips: ChipData[] = showChips
        ? (chipPlacement.at.get(slug) ?? []).map((chip) => {
            const entry = bySlug.get(chip)!;
            return {
              slug: chip,
              label: entry.label,
              title: entry.title,
              category: entry.category,
              icon: icons[entry.preset] ?? '',
              color: colors[entry.preset] ?? '',
              hit: hits.has(chip),
            };
          })
        : [];
      return {
        id: slug,
        type: 'rail',
        position,
        selected: slug === selected,
        draggable: canMove,
        className: cn(`cat-${node.category}`, nodeColorClass(colors[node.preset])),
        data: {
          node,
          icon: icons[node.preset] ?? '',
          color: colors[node.preset] ?? '',
          markers: changed.has(slug) ? [...node.markers, 'changed'] : node.markers,
          loops: showLoops
            ? node.loops.map((name) => loops.get(name)).filter((lane): lane is LoopLane => !!lane)
            : [],
          doneLoops: showLoops
            ? node.loopsDone
                .map((name) => doneLoops.get(name))
                .filter((lane): lane is LoopLane => !!lane)
            : [],
          children,
          open: children > 0 && isOpen(slug),
          hit: hits.has(slug),
          chips,
          chipsOpen: openChips.has(slug),
          toggleChips,
          toggle,
          openDoc,
        },
      };
    });
    const loopNodes: LoopNodeType[] = [...loopPositions].map(([id, position]) => {
      const lane = loops.get(id.slice('loop:'.length))!;
      const expanded = lane.slug === expandedLoop;
      return {
        id,
        type: 'loop',
        position,
        draggable: canMove && !expanded,
        selectable: true,
        zIndex: expanded ? 10 : 2,
        className: cn('rc-loop-node', expanded && 'expanded'),
        data: {
          lane,
          lanes,
          nodes: bySlug,
          expanded,
          selectedTask: selected,
          onToggle: selectLoop,
          onApprove: approve,
          openDoc,
        },
      };
    });
    return [...loopNodes, ...tree];
  }, [displayPositions, loopPositions, bySlug, kids, keep, isOpen, selected, expandedLoop, canMove, changed, hits, loops, doneLoops, lanes, toggle, selectLoop, approve, openDoc, showLoops, showChips, chipPlacement, openChips, toggleChips, icons, colors]);

  const [shownNodes, setShown, onNodesChange] = useNodesState<CanvasNode>(laidOut);
  useEffect(() => setShown(laidOut), [laidOut, setShown]);

  /* Cards wrap their chips and titles differently once rendered; feeding the
     measured heights back into the layout keeps rows from overlapping. The
     ref keeps a height for nodes React Flow has not measured yet, so a
     relayout never drops back to the estimated height. */
  const measuredHeights = useRef(new Map<string, number>());
  useEffect(() => {
    let changed = false;
    for (const node of shownNodes) {
      if (node.type !== 'rail' || !node.measured?.height) continue;
      const height = Math.round(node.measured.height);
      if (measuredHeights.current.get(node.id) !== height) {
        measuredHeights.current.set(node.id, height);
        changed = true;
      }
    }
    if (changed) setHeights(new Map(measuredHeights.current));
  }, [shownNodes]);

  const edges = useMemo<Edge[]>(() => {
    const out: Edge[] = [];
    for (const [parent, ids] of loopAnchors.at) {
      if (!positions.has(parent)) continue;
      for (const id of ids) {
        out.push({
          id: `l:${parent}>${id}`,
          source: parent,
          target: id,
          sourceHandle: 'out',
          targetHandle: 'loop-in',
          type: 'smoothstep',
          className: 'rc-edge rc-edge-loop',
          focusable: false,
        });
      }
    }
    for (const slug of positions.keys()) {
      const node = bySlug.get(slug)!;
      if (node.parent && positions.has(node.parent)) {
        const lit = node.markers.includes('path') || node.markers.includes('focus');
        out.push({
          id: `p:${node.parent}>${slug}`,
          source: node.parent,
          target: slug,
          sourceHandle: 'out',
          targetHandle: 'in',
          type: 'smoothstep',
          className: cn('rc-edge', lit && 'lit'),
          focusable: false,
        });
      }
      if (!links) continue;
      for (const parent of node.also) {
        if (!positions.has(parent)) continue;
        out.push({
          id: `a:${parent}>${slug}`,
          source: parent,
          target: slug,
          sourceHandle: 'out',
          targetHandle: 'in',
          className: 'rc-edge also',
          focusable: false,
        });
      }
      for (const dependency of needs.get(slug) ?? []) {
        if (!positions.has(dependency)) continue;
        const done = bySlug.get(dependency)?.category === 'done';
        out.push({
          id: `d:${slug}>${dependency}`,
          source: dependency,
          target: slug,
          sourceHandle: 'dep-out',
          targetHandle: 'dep-in',
          type: 'default',
          className: cn('rc-edge dep', !done && 'waiting'),
          markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14 },
          label: done ? undefined : 'needs',
          focusable: false,
        });
      }
    }
    if (showReferences) {
      for (const reference of referenceEdges) {
        if (!positions.has(reference.src) || !positions.has(reference.dst)) continue;
        /* A spec shown as a chip under its referencer already carries that
           relation; drawing an edge from the card to its own chip only loops
           out and back. */
        if (chipPlacement.chips.has(reference.dst)) continue;
        out.push({
          id: `r:${reference.src}>${reference.dst}:${reference.via}`,
          source: reference.src,
          target: reference.dst,
          sourceHandle: 'out',
          targetHandle: 'in',
          type: 'smoothstep',
          className: cn(
            'rc-edge ref',
            !reference.readable && 'broken',
            reference.via !== 'self' && 'via-loop',
          ),
          markerEnd: { type: MarkerType.ArrowClosed, width: 12, height: 12 },
          label: reference.via !== 'self' ? `via ${reference.via}` : undefined,
          focusable: false,
        });
      }
    }
    return out;
  }, [positions, bySlug, needs, links, loopAnchors, referenceEdges, showReferences, chipPlacement]);

  const edgeEnds = useMemo(
    () => new Map(edges.map((edge) => [edge.id, [edge.source, edge.target] as const])),
    [edges],
  );

  /* The highlight classes are toggled on the rendered nodes and edges directly,
     not carried in the node data: rebuilding the node list on hover re-renders
     every card and makes the hover blink. An edge stays lit only when both of
     its ends are lit; every other edge dims with the nodes. */
  useEffect(() => {
    const root = canvasRef.current;
    if (!root) return;
    for (const el of root.querySelectorAll<HTMLElement>('.react-flow__node')) {
      const id = el.getAttribute('data-id') ?? '';
      const lit = highlight.lit.has(id);
      el.classList.toggle('rc-active', highlight.active === id);
      el.classList.toggle('rc-lit', highlight.on && lit);
      el.classList.toggle('rc-dim', highlight.on && !lit);
    }
    for (const el of root.querySelectorAll<SVGGElement>('.react-flow__edge')) {
      const ends = edgeEnds.get(el.getAttribute('data-id') ?? '');
      const lit = !!ends && highlight.lit.has(ends[0]) && highlight.lit.has(ends[1]);
      el.classList.toggle('rc-edge-lit', highlight.on && lit);
      el.classList.toggle('rc-edge-dim', highlight.on && !lit);
    }
  }, [highlight, shownNodes, edgeEnds]);

  const subtree = useCallback(
    (slug: string): Set<string> => {
      const found = new Set<string>([slug]);
      const stack = [slug];
      while (stack.length) {
        for (const child of kids.get(stack.pop()!) ?? []) {
          if (found.has(child.slug)) continue;
          found.add(child.slug);
          stack.push(child.slug);
        }
      }
      return found;
    },
    [kids],
  );

  const dropTarget = useCallback(
    (dragged: CardNode): string => {
      const own = subtree(dragged.id);
      const current = bySlug.get(dragged.id)?.parent;
      const width = dragged.measured?.width ?? WIDTH;
      const height = dragged.measured?.height ?? CARD_H;
      const overlap = (node: CardNode) =>
        Math.max(
          0,
          Math.min(dragged.position.x + width, node.position.x + (node.measured?.width ?? WIDTH)) -
            Math.max(dragged.position.x, node.position.x),
        ) *
        Math.max(
          0,
          Math.min(dragged.position.y + height, node.position.y + (node.measured?.height ?? CARD_H)) -
            Math.max(dragged.position.y, node.position.y),
        );
      let over = '';
      let best = 0;
      for (const node of flow.getIntersectingNodes(dragged) as CanvasNode[]) {
        if (node.type !== 'rail') continue;
        const card = node as CardNode;
        const area = overlap(card);
        if (!own.has(card.id) && area > best) {
          best = area;
          over = card.id;
        }
      }
      return over && over !== current ? over : '';
    },
    [flow, subtree, bySlug],
  );

  const mark = useCallback(
    (slug: string) => {
      if (target.current === slug) return;
      target.current = slug;
      setShown((current) =>
        current.map((node) => {
          if (node.type !== 'rail') return node;
          return {
            ...node,
            className: cn(`cat-${node.data.node.category}`, node.id === slug && 'drop-target'),
          };
        }),
      );
    },
    [setShown],
  );

  const centerOn = useCallback(
    (id: string, zoom = 1, duration = 0): boolean => {
      const node = flow.getNode(id) as CanvasNode | undefined;
      if (!node) return false;
      const width = node.measured?.width ?? (node.type === 'loop' ? LOOP_WIDTH : WIDTH);
      const height = node.measured?.height ?? (node.type === 'loop' ? LOOP_HEIGHT : CARD_H);
      void flow.setCenter(node.position.x + width / 2, node.position.y + height / 2, { zoom, duration });
      return true;
    },
    [flow],
  );

  /* The first view opens on the work in motion: the live loop if one exists,
     then the next queue item, then the focus container, once. The view stays
     where the person left it when the tree re-lays out. */
  const initialFocus = useMemo(() => {
    const waiting = lanes.find(isWaiting);
    const lane = waiting ?? lanes[0];
    if (lane) return `loop:${lane.slug}`;
    const next = nodes.find((node) => node.markers.includes('next'));
    if (next) return next.slug;
    return nodes.find((node) => node.markers.includes('focus'))?.slug ?? '';
  }, [lanes, nodes]);

  const centered = useRef('');
  useEffect(() => {
    if (!initialized || !initialFocus || centered.current === initialFocus) return;
    if (!placement.cards.has(initialFocus) && !placement.loops.has(initialFocus)) return;
    /* Open on the work in motion together with the card that holds it: a
       live loop alone would hide the parent it hangs from. */
    const anchor = loopAnchors.at.size
      ? [...loopAnchors.at].find(([, ids]) => ids.includes(initialFocus))?.[0]
      : initialFocus.startsWith('loop:')
        ? undefined
        : bySlug.get(initialFocus)?.parent ?? undefined;
    const context = [initialFocus, ...(anchor && positions.has(anchor) ? [anchor] : [])];
    let tries = 0;
    let frame = 0;
    const center = () => {
      const ready = context.every((id) => !!flow.getNode(id));
      if (ready && context.length > 1) {
        centered.current = initialFocus;
        void flow.fitView({ nodes: context.map((id) => ({ id })), padding: 0.35, maxZoom: 1, duration: 0 });
        return;
      }
      if (centerOn(initialFocus, 1, 0)) {
        centered.current = initialFocus;
        return;
      }
      if (tries++ < 20) frame = requestAnimationFrame(center);
    };
    frame = requestAnimationFrame(center);
    return () => cancelAnimationFrame(frame);
  }, [centerOn, initialized, initialFocus, placement, loopAnchors, positions, bySlug, flow]);

  /* Selecting a loop fits its measured frame; collapsing fits everything. */
  const previousLoop = useRef(expandedLoop);
  const fittedLoop = useRef('');
  useEffect(() => {
    if (!expandedLoop) {
      fittedLoop.current = '';
      if (previousLoop.current) void flow.fitView({ padding: 0.15, duration: 350 });
      previousLoop.current = '';
      return;
    }
    previousLoop.current = expandedLoop;
    if (fittedLoop.current === expandedLoop) return;
    const id = `loop:${expandedLoop}`;
    let tries = 0;
    const fit = () => {
      const node = flow.getNode(id) as CanvasNode | undefined;
      const width = node?.measured?.width ?? 0;
      if (width < 700) {
        if (tries++ < 30) requestAnimationFrame(fit);
        return;
      }
      fittedLoop.current = expandedLoop;
      void flow.fitView({ nodes: [{ id }], padding: 0.12, maxZoom: 1.05, duration: 350 });
    };
    const frame = requestAnimationFrame(fit);
    return () => cancelAnimationFrame(frame);
  }, [expandedLoop, flow, shownNodes]);

  /* A find or a facet narrows what is drawn: the camera frames the kept set
     (every hit with the ancestors that hold it, a spec chip through the card
     that carries it, a loop task through its loop). The zoom has a floor so a
     large result stays readable; when the set is taller than the viewport at
     that floor, the camera lands on the first hit instead of the middle of
     the tree. Clearing the filter frames the whole map again. */
  const fitted = useRef<Set<string> | null | undefined>(undefined);
  useEffect(() => {
    if (fitted.current === visible) return;
    const was = fitted.current;
    if (visible) {
      const ids = new Set<string>();
      const hitIds: string[] = [];
      for (const slug of visible) {
        if (positions.has(slug)) {
          ids.add(slug);
          hitIds.push(slug);
        }
        const anchor = placedChips.get(slug);
        if (anchor && positions.has(anchor)) ids.add(anchor);
      }
      for (const lane of lanes) {
        const id = `loop:${lane.slug}`;
        if (loopPositions.has(id) && lane.tasks.some((task) => visible.has(task.slug))) ids.add(id);
      }
      if (!ids.size) return;
      fitted.current = visible;
      const floor = 0.32;
      const target = hitIds.find((id) => bySlug.get(id)?.markers.includes('focus')) ?? hitIds[0];
      if (target) {
        const at = displayPositions.get(target) ?? positions.get(target);
        const height = flow.getNode(target)?.measured?.height ?? CARD_H;
        void flow.setCenter((at?.x ?? 0) + WIDTH / 2, (at?.y ?? 0) + height / 2, { zoom: floor, duration: 0 });
      }
      void flow.fitView({ nodes: [...ids].map((id) => ({ id })), padding: 0.25, minZoom: floor, maxZoom: 1.1, duration: 350 });
      return;
    }
    fitted.current = visible;
    if (was) void flow.fitView({ padding: 0.15, duration: 350 });
  }, [visible, positions, loopPositions, displayPositions, placedChips, lanes, bySlug, flow]);

  useEffect(() => {
    if (fromCanvas.current) {
      fromCanvas.current = false;
      return;
    }
    const at = selected ? displayPositions.get(selected) : undefined;
    if (at) void flow.setCenter(at.x + WIDTH / 2, at.y + CARD_H / 2, { zoom: Math.max(flow.getZoom(), 0.8), duration: 350 });
  }, [selected, displayPositions, flow]);

  const focus = nodes.find((node) => node.markers.includes('focus'));

  /* Escape leaves the expanded canvas; the button stays as the visible way out. */
  useEffect(() => {
    if (!maxed) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMaxed(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [maxed]);

  return (
    <div className={cn('rc-canvas', maxed && 'rc-canvas-full')} ref={canvasRef}>
      <ReactFlow<CanvasNode, Edge>
        nodes={shownNodes}
        edges={edges}
        nodeTypes={NODE_TYPES}
        onNodesChange={onNodesChange}
        colorMode={theme}
        minZoom={0.05}
        maxZoom={1.75}
        zoomOnScroll={false}
        preventScrolling={false}
        nodesConnectable={false}
        elementsSelectable
        selectNodesOnDrag={false}
        attributionPosition="top-right"
        onNodeMouseEnter={(_, node) => {
          if (selected) return;
          setHovered(node.id);
        }}
        onNodeMouseLeave={(_, node) => setHovered((current) => (current === node.id ? '' : current))}
        onNodeClick={(_, node) => {
          fromCanvas.current = true;
          if (node.type === 'loop') {
            openDoc(node.id.slice('loop:'.length));
            return;
          }
          openDoc(node.id);
        }}
        onNodeDoubleClick={(_, node) => {
          if (node.type !== 'rail') return;
          if ((kids.get(node.id) ?? []).length) toggle(node.id);
        }}
        onNodeDrag={(_, node) => {
          if (node.type !== 'rail') return;
          mark(dropTarget(node as CardNode));
        }}
        onNodeDragStop={(_, node) => {
          const position = { x: node.position.x, y: node.position.y };
          if (node.type === 'loop') {
            setMoved((current) => new Map(current).set(node.id, position));
            return;
          }
          const card = node as CardNode;
          const dst = dropTarget(card);
          mark('');
          if (dst) {
            setShown(laidOut);
            propose(card.id, dst);
            return;
          }
          setMoved((current) => new Map(current).set(card.id, position));
        }}
      >
        <Background variant={BackgroundVariant.Dots} gap={22} size={1.2} />
        <Controls showInteractive={false} />
        {expandedLoop ? null : (
          <MiniMap
            pannable
            zoomable
            style={{ width: 168, height: 112 }}
            nodeClassName={(node) => `rc-mini ${String(node.className ?? '')}`}
            nodeBorderRadius={6}
          />
        )}
        <Panel position="top-left" className="rc-tools">
          {expandedLoop ? (
            <button type="button" className="rf-chip on" onClick={() => selectLoop(expandedLoop)}>
              Whole project
            </button>
          ) : null}
          <button type="button" className="rf-chip" onClick={() => void flow.fitView({ padding: 0.15, duration: 350 })}>
            Fit all
          </button>
          {moved.size ? (
            <button type="button" className="rf-chip" onClick={() => setMoved(new Map())}>
              Reset layout
            </button>
          ) : null}
          {focus && positions.has(focus.slug) ? (
            <button
              type="button"
              className="rf-chip"
              onClick={() => void flow.fitView({ nodes: [{ id: focus.slug }, ...(kids.get(focus.slug) ?? []).map((child) => ({ id: child.slug }))], padding: 0.35, maxZoom: 1.1, duration: 350 })}
            >
              <Target size={13} aria-hidden="true" /> Focus
            </button>
          ) : null}
          <button type="button" className={cn('rf-chip', links && 'on')} aria-pressed={links} onClick={() => setLinks((value) => !value)}>
            <GitBranch size={13} aria-hidden="true" /> Dependencies
          </button>
          <button
            type="button"
            className={cn('rf-chip', showChips && 'on')}
            aria-pressed={showChips}
            title="Show the spec documents attached to the item that references them"
            onClick={() => setShowChips((value) => !value)}
          >
            Specs
          </button>
          <button type="button" className={cn('rf-chip', maxed && 'on')} aria-pressed={maxed} onClick={() => setMaxed((value) => !value)}>
            {maxed ? <Minimize2 size={13} aria-hidden="true" /> : <Maximize2 size={13} aria-hidden="true" />}
            {maxed ? 'Collapse' : 'Expand'}
          </button>
          {canMove ? <span className="rc-hint">Drag a node to place it; drop a card on another card to move its branch.</span> : null}
        </Panel>
      </ReactFlow>
    </div>
  );
}
