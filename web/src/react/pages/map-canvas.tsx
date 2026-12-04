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
import { ChevronDown, GitBranch, Target } from '../icons';
import { cn } from '../ui';
import { LoopFlowNode, type LoopNodeType } from './loop-node';
import { MARKER_LABEL, isWaiting, stepName, stepText, type LoopLane, type MapNode } from './map';

const COL = 296;
const ROW = 96;
const WIDTH = 252;
const ROOT_GAP = 0.5;

interface CardData extends Record<string, unknown> {
  node: MapNode;
  markers: string[];
  loops: LoopLane[];
  children: number;
  open: boolean;
  hit: boolean;
  toggle: (slug: string) => void;
}

type CardNode = Node<CardData, 'rail'>;
type CanvasNode = CardNode | LoopNodeType;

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
  selected: string;
  expandedLoop: string;
  theme: 'light' | 'dark' | 'system';
  canMove: boolean;
  select: (slug: string) => void;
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
  const { node, markers, loops, children, open, hit, toggle } = data;
  const share = node.rollup?.total ? Math.round((node.rollup.complete / node.rollup.total) * 100) : 0;
  const waiting = loops.some(isWaiting);
  return (
    <div
      className={cn(
        'rc-card',
        `cat-${node.category}`,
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
        <span className="rc-kind">{node.label}</span>
        {node.status ? <span className={cn('rm-status', `cat-${node.category}`)}>{node.status}</span> : null}
      </div>
      <div className="rc-title" title={`${node.title} (${node.slug})`}>{node.title}</div>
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

const NODE_TYPES = { rail: Card, loop: LoopFlowNode };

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
  selected,
  expandedLoop,
  theme,
  canMove,
  select,
  selectLoop,
  approve,
  openDoc,
  toggle,
  propose,
}: MapCanvasProps) {
  const flow = useReactFlow<CanvasNode, Edge>();
  const initialized = useNodesInitialized();
  const [links, setLinks] = useState(true);
  const fromCanvas = useRef(false);
  const fitted = useRef(false);
  const target = useRef('');

  const bySlug = useMemo(() => new Map(nodes.map((node) => [node.slug, node])), [nodes]);
  const lanes = useMemo(
    () => [...loops.values()].filter((lane) => lane.tasks.length > 0),
    [loops],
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

  const placement = useMemo(
    () => layout(roots, kids, keep, isOpen, loopAnchors.at),
    [roots, kids, keep, isOpen, loopAnchors],
  );
  const positions = placement.cards;

  const loopPositions = useMemo(() => {
    const placed = new Map<string, { x: number; y: number }>();
    const treeTop = placement.cards.size
      ? Math.min(...[...placement.cards.values()].map((position) => position.y))
      : 0;
    let fallback = 0;
    for (const lane of lanes) {
      const id = `loop:${lane.slug}`;
      if (lane.slug === expandedLoop) {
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
  }, [lanes, expandedLoop, placement]);

  const laidOut = useMemo<CanvasNode[]>(() => {
    const tree: CardNode[] = [...positions].map(([slug, position]) => {
      const node = bySlug.get(slug)!;
      const children = (kids.get(slug) ?? []).filter((child) => keep(child.slug)).length;
      return {
        id: slug,
        type: 'rail',
        position,
        selected: slug === selected,
        draggable: canMove,
        className: `cat-${node.category}`,
        data: {
          node,
          markers: changed.has(slug) ? [...node.markers, 'changed'] : node.markers,
          loops: node.loops
            .map((name) => loops.get(name))
            .filter((lane): lane is LoopLane => !!lane),
          children,
          open: children > 0 && isOpen(slug),
          hit: hits.has(slug),
          toggle,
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
        draggable: false,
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
  }, [positions, loopPositions, bySlug, kids, keep, isOpen, selected, expandedLoop, canMove, changed, hits, loops, lanes, toggle, selectLoop, approve, openDoc]);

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
    return out;
  }, [positions, bySlug, needs, links, loopAnchors]);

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
        if (node.type === 'loop') continue;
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
          if (node.type === 'loop') return node;
          return {
            ...node,
            className: cn(`cat-${node.data.node.category}`, node.id === slug && 'drop-target'),
          };
        }),
      );
    },
    [setShown],
  );

  /* One fit when the cards are measured. React Flow's own fitView prop re-runs
     when a selected card re-initializes and can zoom the map out under the
     person's click; the explicit Fit all button stays for later. */
  useEffect(() => {
    if (fitted.current || selected || expandedLoop || !initialized || !positions.size) return;
    fitted.current = true;
    const frame = requestAnimationFrame(() => {
      void flow.fitView({ padding: 0.15, maxZoom: 1, duration: 0 });
    });
    return () => cancelAnimationFrame(frame);
  }, [expandedLoop, flow, initialized, positions, selected]);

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
    const at = selected ? positions.get(selected) : undefined;
    if (at) void flow.setCenter(at.x + WIDTH / 2, at.y + 36, { zoom: Math.max(flow.getZoom(), 0.8), duration: 350 });
  }, [selected, positions, flow]);

  const focus = nodes.find((node) => node.markers.includes('focus'));

  return (
    <div className="rc-canvas">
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
          if (node.type === 'loop') {
            const slug = node.id.slice('loop:'.length);
            if (slug !== expandedLoop) selectLoop(slug);
            return;
          }
          fromCanvas.current = true;
          select(node.id);
        }}
        onNodeDoubleClick={(_, node) => {
          if (node.type === 'loop') return;
          if ((kids.get(node.id) ?? []).length) toggle(node.id);
        }}
        onPaneClick={() => {
          if (selected) select(selected);
        }}
        onNodeDrag={(_, node) => {
          if (node.type === 'loop') return;
          mark(dropTarget(node as CardNode));
        }}
        onNodeDragStop={(_, node) => {
          if (node.type === 'loop') return;
          const card = node as CardNode;
          const dst = dropTarget(card);
          mark('');
          setShown(laidOut);
          if (dst) propose(card.id, dst);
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
          {canMove ? <span className="rc-hint">Drag a card onto a new parent to move its branch.</span> : null}
        </Panel>
      </ReactFlow>
    </div>
  );
}
