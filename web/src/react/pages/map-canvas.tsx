/* The canvas view of the project map. It draws the tree the engine's `map`
   read resolved: placement, markers and rollups arrive ready, the canvas only
   lays them out left to right. Dropping a node on another proposes a branch
   move; the page confirms it and the engine decides (`link --replace`). */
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

const COL = 296;
const ROW = 96;
const WIDTH = 252;
const ROOT_GAP = 0.5;

const LAYER_PAD = 26;
const LAYER_HEAD = 40;
const LAYER_GAP = 38;
const LAYER_MIN_WIDTH = 320;
const LAYER_MIN_HEIGHT = 220;
const LAYER_CARD_H = 178;
const LAYER_CARD_GAP_X = 30;
const LAYER_CARD_GAP_Y = 22;
const LAYER_MAX_PER_AXIS = 4;
const LAYER_TOP = 24;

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
  toggle: (slug: string) => void;
  openDoc: (id: string) => void;
}

interface LayerData extends Record<string, unknown> {
  id: string;
  title: string;
  presets: string[];
  count: number;
}

type CardNode = Node<CardData, 'rail'>;
type LayerNodeType = Node<LayerData, 'layer'>;
type CanvasNode = CardNode | LoopNodeType | LayerNodeType;

const LOOP_WIDTH = 300;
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

export default function MapCanvas(props: MapCanvasProps) {
  return (
    <ReactFlowProvider>
      <Canvas {...props} />
    </ReactFlowProvider>
  );
}

const Card = memo(function Card({ data, selected }: NodeProps<CardNode>) {
  const { node, icon, color, markers, loops, doneLoops, children, open, hit, toggle, openDoc } = data;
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
      <Handle type="target" position={Position.Left} id="in" isConnectable={false} />
      <Handle type="source" position={Position.Right} id="out" isConnectable={false} />
      <Handle type="target" position={Position.Top} id="dep-in" isConnectable={false} />
      <Handle type="source" position={Position.Bottom} id="dep-out" isConnectable={false} />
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
    </div>
  );
});

const LayerBand = memo(function LayerBand({ data }: NodeProps<LayerNodeType>) {
  return (
    <div className="rc-layer" data-layer={data.id}>
      <div className="rc-layer-head">
        <span className="rc-layer-title">{data.title}</span>
        <span className="rc-layer-count">{data.count}</span>
      </div>
      {data.presets.length ? <span className="rc-layer-presets">{data.presets.join(' / ')}</span> : null}
    </div>
  );
});

const NODE_TYPES = { rail: Card, loop: LoopFlowNode, layer: LayerBand };

/* A tidy left-to-right tree: leaves take consecutive rows, a parent sits
   midway between its first and last shown child, depth sets the column. A
   loop node takes the row its member tasks would have taken. */
function layout(
  roots: string[],
  kids: Map<string, MapNode[]>,
  keep: (slug: string) => boolean,
  isOpen: (slug: string) => boolean,
  loopsAt: Map<string, string[]>,
): { cards: Map<string, { x: number; y: number }>; loops: Map<string, { x: number; y: number }> } {
  const cards = new Map<string, { x: number; y: number }>();
  const loops = new Map<string, { x: number; y: number }>();
  let cursor = 0;
  const placeLoop = (id: string, depth: number): number => {
    const y = cursor * ROW;
    cursor += 1;
    loops.set(id, { x: depth * COL, y });
    return y;
  };
  const place = (slug: string, depth: number): number => {
    cards.set(slug, { x: depth * COL, y: 0 });
    const children = isOpen(slug)
      ? (kids.get(slug) ?? []).filter((child) => keep(child.slug) && !cards.has(child.slug))
      : [];
    const loopIds = loopsAt.get(slug) ?? [];
    const leaves = [
      ...children.map((child) => ({ id: child.slug, loop: false })),
      ...loopIds.map((id) => ({ id, loop: true })),
    ];
    let y: number;
    if (!leaves.length) {
      y = cursor * ROW;
      cursor += 1;
    } else {
      const ys = leaves.map((leaf) => (leaf.loop ? placeLoop(leaf.id, depth + 1) : place(leaf.id, depth + 1)));
      y = (ys[0] + ys[ys.length - 1]) / 2;
    }
    cards.set(slug, { x: depth * COL, y });
    return y;
  };
  for (const root of roots) {
    if (!keep(root) || cards.has(root)) continue;
    place(root, 0);
    cursor += ROOT_GAP;
  }
  return { cards, loops };
}

interface LayerSlot {
  id: string;
  title: string;
  presets: string[];
  count: number;
  x: number;
  y: number;
  width: number;
  height: number;
}

interface LayerLayout {
  cards: Map<string, { x: number; y: number }>;
  loops: Map<string, { x: number; y: number }>;
  layers: LayerSlot[];
}

function layerLayout(
  nodes: MapNode[],
  bySlug: Map<string, MapNode>,
  keep: (slug: string) => boolean,
  isOpen: (slug: string) => boolean,
  canvas: CanvasConfig,
): LayerLayout {
  const cards = new Map<string, { x: number; y: number }>();
  const layers: LayerSlot[] = [];
  const visibleNodes = nodes.filter((node) => {
    if (!keep(node.slug)) return false;
    let ancestor = node.parent;
    const seen = new Set<string>();
    while (ancestor && !seen.has(ancestor)) {
      seen.add(ancestor);
      if (bySlug.has(ancestor) && !isOpen(ancestor)) return false;
      ancestor = bySlug.get(ancestor)?.parent ?? null;
    }
    return true;
  });
  const groups = canvas.layers.map((layer) => ({
    id: layer.id,
    title: layer.title,
    presets: layer.presets,
    cards: visibleNodes.filter((node) => layer.presets.includes(node.preset)),
  }));
  const layered = new Set(groups.flatMap((group) => group.presets));
  const extras = visibleNodes.filter((node) => !layered.has(node.preset));
  if (extras.length) {
    groups.push({ id: 'other', title: 'Other', presets: [], cards: extras });
  }
  const axis = canvas.orientation === 'vertical' ? 'vertical' : 'horizontal';
  const bands = groups.map((group) => {
    const count = group.cards.length;
    let cols: number;
    let rows: number;
    if (axis === 'vertical') {
      cols = count ? Math.min(LAYER_MAX_PER_AXIS, count) : 1;
      rows = count ? Math.ceil(count / cols) : 0;
    } else {
      rows = count ? Math.min(LAYER_MAX_PER_AXIS, count) : 1;
      cols = count ? Math.ceil(count / rows) : 0;
    }
    return { ...group, count, cols, rows };
  });

  if (axis === 'vertical') {
    const maxCols = Math.max(1, ...bands.map((band) => band.cols));
    const width = Math.max(
      LAYER_MIN_WIDTH,
      LAYER_PAD * 2 + maxCols * WIDTH + Math.max(0, maxCols - 1) * LAYER_CARD_GAP_X,
    );
    let top = LAYER_TOP;
    for (const band of bands) {
      const height = band.count
        ? LAYER_HEAD + LAYER_PAD * 2 + band.rows * LAYER_CARD_H + Math.max(0, band.rows - 1) * LAYER_CARD_GAP_Y
        : LAYER_HEAD + 54;
      layers.push({
        id: band.id,
        title: band.title,
        presets: band.presets,
        count: band.count,
        x: 0,
        y: top,
        width,
        height,
      });
      band.cards.forEach((node, index) => {
        const col = index % band.cols;
        const row = Math.floor(index / band.cols);
        cards.set(node.slug, {
          x: LAYER_PAD + col * (WIDTH + LAYER_CARD_GAP_X),
          y: top + LAYER_HEAD + LAYER_PAD + row * (LAYER_CARD_H + LAYER_CARD_GAP_Y),
        });
      });
      top += height + LAYER_GAP;
    }
  } else {
    const maxRows = Math.max(1, ...bands.map((band) => band.rows));
    const height = Math.max(
      LAYER_MIN_HEIGHT,
      LAYER_HEAD + LAYER_PAD * 2 + maxRows * LAYER_CARD_H + Math.max(0, maxRows - 1) * LAYER_CARD_GAP_Y,
    );
    let left = 0;
    for (const band of bands) {
      const cols = Math.max(1, band.cols);
      const width = Math.max(
        LAYER_MIN_WIDTH,
        LAYER_PAD * 2 + cols * WIDTH + Math.max(0, cols - 1) * LAYER_CARD_GAP_X,
      );
      layers.push({
        id: band.id,
        title: band.title,
        presets: band.presets,
        count: band.count,
        x: left,
        y: LAYER_TOP,
        width,
        height,
      });
      band.cards.forEach((node, index) => {
        const rows = Math.max(1, band.rows);
        const col = Math.floor(index / rows);
        const row = index % rows;
        cards.set(node.slug, {
          x: left + LAYER_PAD + col * (WIDTH + LAYER_CARD_GAP_X),
          y: LAYER_TOP + LAYER_HEAD + LAYER_PAD + row * (LAYER_CARD_H + LAYER_CARD_GAP_Y),
        });
      });
      left += width + LAYER_GAP;
    }
  }
  return { cards, loops: new Map(), layers };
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
  const [links, setLinks] = useState(true);
  const [maxed, setMaxed] = useState(false);
  const [moved, setMoved] = useState<Map<string, { x: number; y: number }>>(() => new Map());
  const fromCanvas = useRef(false);
  const fitted = useRef(false);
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

  const loopAnchors = useMemo(() => {
    const at = new Map<string, string[]>();
    const anchored = new Set<string>();
    for (const lane of lanes) {
      const parents = new Set(
        lane.tasks
          .map((task) => bySlug.get(task.slug)?.parent)
          .filter((parent): parent is string => !!parent && keep(parent)),
      );
      if (parents.size !== 1) continue;
      const parent = [...parents][0];
      const id = `loop:${lane.slug}`;
      at.set(parent, [...(at.get(parent) ?? []), id]);
      anchored.add(lane.slug);
    }
    return { at, anchored };
  }, [lanes, bySlug, keep]);

  const layered = useMemo(
    () =>
      canvas.layers.length
        ? layerLayout(nodes, bySlug, keep, isOpen, canvas)
        : null,
    [canvas, nodes, bySlug, keep, isOpen],
  );
  const placement = useMemo(
    () => layered ?? layout(roots, kids, keep, isOpen, loopAnchors.at),
    [layered, roots, kids, keep, isOpen, loopAnchors],
  );
  const layerSlots = useMemo(() => layered?.layers ?? [], [layered]);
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

  const laidOut = useMemo<CanvasNode[]>(() => {
    const layerNodes: LayerNodeType[] = layerSlots.map((layer) => ({
      id: `layer:${layer.id}`,
      type: 'layer',
      position: { x: layer.x, y: layer.y },
      style: { width: layer.width, height: layer.height },
      selectable: false,
      draggable: false,
      focusable: false,
      zIndex: -1,
      className: 'rc-layer-node',
      data: {
        id: layer.id,
        title: layer.title,
        presets: layer.presets,
        count: layer.count,
      },
    }));
    const tree: CardNode[] = [...displayPositions].map(([slug, position]) => {
      const node = bySlug.get(slug)!;
      const children = (kids.get(slug) ?? []).filter((child) => keep(child.slug)).length;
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
    return [...layerNodes, ...loopNodes, ...tree];
  }, [displayPositions, loopPositions, bySlug, kids, keep, isOpen, selected, expandedLoop, canMove, changed, hits, loops, doneLoops, lanes, toggle, selectLoop, approve, openDoc, layerSlots, showLoops, icons, colors]);

  const [shown, setShown, onNodesChange] = useNodesState<CanvasNode>(laidOut);
  useEffect(() => setShown(laidOut), [laidOut, setShown]);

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
  }, [positions, bySlug, needs, links, loopAnchors, referenceEdges, showReferences]);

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
      const height = dragged.measured?.height ?? ROW;
      const overlap = (node: CardNode) =>
        Math.max(
          0,
          Math.min(dragged.position.x + width, node.position.x + (node.measured?.width ?? WIDTH)) -
            Math.max(dragged.position.x, node.position.x),
        ) *
        Math.max(
          0,
          Math.min(dragged.position.y + height, node.position.y + (node.measured?.height ?? ROW)) -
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
      const height = node.measured?.height ?? (node.type === 'loop' ? 160 : 88);
      void flow.setCenter(node.position.x + width / 2, node.position.y + height / 2, { zoom, duration });
      return true;
    },
    [flow],
  );

  /* The first view opens on the work in motion: the live loop if one exists,
     then the next queue item, then the focus container. A project with none of
     those falls back to the whole tree. */
  const initialFocus = useMemo(() => {
    const waiting = lanes.find(isWaiting);
    const lane = waiting ?? lanes[0];
    if (lane) return `loop:${lane.slug}`;
    const next = nodes.find((node) => node.markers.includes('next'));
    if (next) return next.slug;
    return nodes.find((node) => node.markers.includes('focus'))?.slug ?? '';
  }, [lanes, nodes]);

  useEffect(() => {
    if (fitted.current || selected || expandedLoop || !initialized) return;
    if (!positions.size && !lanes.length) return;
    fitted.current = true;
    const frame = requestAnimationFrame(() => {
      if (!initialFocus || !centerOn(initialFocus, 1, 0)) {
        void flow.fitView({ padding: 0.15, maxZoom: 1, duration: 0 });
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [centerOn, expandedLoop, flow, initialFocus, initialized, lanes.length, positions, selected]);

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
  }, [expandedLoop, flow, shown]);

  /* Find and an outside selection pan the camera; a click on the canvas
     never moves what the person just clicked. */
  useEffect(() => {
    if (!hits.size) return;
    const ids = [...hits].filter((slug) => positions.has(slug)).map((id) => ({ id }));
    if (ids.length) void flow.fitView({ nodes: ids, padding: 0.3, maxZoom: 1.1, duration: 350 });
  }, [hits, positions, flow]);

  useEffect(() => {
    if (fromCanvas.current) {
      fromCanvas.current = false;
      return;
    }
    const at = selected ? displayPositions.get(selected) : undefined;
    if (at) void flow.setCenter(at.x + WIDTH / 2, at.y + 36, { zoom: Math.max(flow.getZoom(), 0.8), duration: 350 });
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
    <div className={cn('rc-canvas', maxed && 'rc-canvas-full')}>
      <ReactFlow<CanvasNode, Edge>
        nodes={shown}
        edges={edges}
        nodeTypes={NODE_TYPES}
        onNodesChange={onNodesChange}
        colorMode={theme}
        minZoom={0.15}
        maxZoom={1.75}
        zoomOnScroll={false}
        preventScrolling={false}
        nodesConnectable={false}
        elementsSelectable
        selectNodesOnDrag={false}
        attributionPosition="top-right"
        onNodeClick={(_, node) => {
          if (node.type === 'layer') return;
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
          if (node.type === 'layer') return;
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
