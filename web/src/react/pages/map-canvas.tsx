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
  doneLoops: LoopLane[];
  children: number;
  open: boolean;
  hit: boolean;
  toggle: (slug: string) => void;
  openDoc: (id: string) => void;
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
  doneLoops: Map<string, LoopLane>;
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
  const { node, markers, loops, doneLoops, children, open, hit, toggle, openDoc } = data;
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
  doneLoops,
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
  const [moved, setMoved] = useState<Map<string, { x: number; y: number }>>(() => new Map());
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
    const tree: CardNode[] = [...displayPositions].map(([slug, position]) => {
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
          doneLoops: node.loopsDone
            .map((name) => doneLoops.get(name))
            .filter((lane): lane is LoopLane => !!lane),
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
    return [...loopNodes, ...tree];
  }, [displayPositions, loopPositions, bySlug, kids, keep, isOpen, selected, expandedLoop, canMove, changed, hits, loops, doneLoops, lanes, toggle, selectLoop, approve, openDoc]);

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
          fromCanvas.current = true;
          if (node.type === 'loop') {
            openDoc(node.id.slice('loop:'.length));
            return;
          }
          openDoc(node.id);
        }}
        onNodeDoubleClick={(_, node) => {
          if (node.type === 'loop') return;
          if ((kids.get(node.id) ?? []).length) toggle(node.id);
        }}
        onNodeDrag={(_, node) => {
          if (node.type === 'loop') return;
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
          {canMove ? <span className="rc-hint">Drag a node to place it; drop a card on another card to move its branch.</span> : null}
        </Panel>
      </ReactFlow>
    </div>
  );
}
