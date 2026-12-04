/* The loop renderer used by the React Flow canvas: one compact node in the
   general picture, and the same node expanded into the parent frame. It is a
   canvas node, not a page-level band. */
import { memo, type MouseEvent } from 'react';
import { Handle, Position, type Node, type NodeProps } from '@xyflow/react';
import { cn } from '../ui';
import {
  artifactCount,
  canonicalLoop,
  isWaiting,
  stepText,
  StepRail,
  taskLoops,
  taskResult,
  type LoopLane,
} from './loop-model';

interface NodeLite {
  title: string;
  parent: string | null;
  attachments: number;
}

export interface LoopNodeData extends Record<string, unknown> {
  lane: LoopLane;
  lanes: LoopLane[];
  nodes: Map<string, NodeLite>;
  expanded: boolean;
  selectedTask: string;
  onToggle: (slug: string) => void;
  onApprove: (lane: LoopLane) => void;
  openDoc: (id: string) => void;
}

export type LoopNodeType = Node<LoopNodeData, 'loop'>;

function stop(event: MouseEvent) {
  event.stopPropagation();
}

export const LoopFlowNode = memo(function LoopFlowNode({ data }: NodeProps<LoopNodeType>) {
  const { lane, lanes, nodes, expanded, selectedTask, onToggle, onApprove, openDoc } = data;
  if (!expanded) {
    return (
      <div
        className={cn(
          'rc-loopnode compact',
          lane.blocked && 'blocked',
          lane.complete && 'complete',
          isWaiting(lane) && 'waiting',
        )}
        data-loop={lane.slug}
        title={`${lane.title} (${lane.slug})`}
        aria-label={`Loop instance ${lane.title}, ${stepText(lane)}`}
      >
        <Handle type="target" position={Position.Left} id="loop-in" isConnectable={false} />
        <Handle type="source" position={Position.Right} id="loop-out" isConnectable={false} />
        <div
          className={cn(
            'rm-loopcard',
            lane.blocked && 'blocked',
            lane.complete && 'complete',
            isWaiting(lane) && 'waiting',
          )}
        >
          <span className="rm-loopcard-top">
            <span className="rm-loopcard-tag">{`Loop instance / ${lane.state} / ${lane.recipe || 'no recipe'}`}</span>
            {isWaiting(lane) ? <span className="rm-loopcard-need">Needs you</span> : null}
          </span>
          <span className="rm-loopcard-title">{lane.title}</span>
          <span className="rm-loopcard-step">
            <StepRail step={lane.step} />
            <span>{stepText(lane)}</span>
          </span>
          <span className="rm-loopcard-counts">
            {`${lane.tasks.length} task${lane.tasks.length === 1 ? '' : 's'} / ${artifactCount(lane)} artifact links`}
          </span>
          <span className="rm-loopcard-chips">
            {lane.tasks.slice(0, 2).map((task) => (
              <span className="rm-loopcard-chip" key={task.slug}>{task.title}</span>
            ))}
            {lane.tasks.length > 2 ? <span className="rm-loopcard-chip">{`+${lane.tasks.length - 2}`}</span> : null}
          </span>
          <span className="rm-loopcard-actions">
            <button
              type="button"
              className="rf-chip nodrag nopan"
              onClick={(event) => { stop(event); onToggle(lane.slug); }}
            >
              Expand frame
            </button>
            <span className="rm-loopcard-hint">Click the card to open the loop</span>
          </span>
        </div>
      </div>
    );
  }

  return (
    <article
      className="rc-loopnode frame"
      data-loop={lane.slug}
      title={`${lane.title} (${lane.slug})`}
      aria-label={`Expanded loop instance: ${lane.title}`}
    >
      <div className="rm-loopframe">
        <header className="rm-loopframe-head">
          <div className="rm-loopframe-top">
            <span className="rm-loopframe-tag">{`Loop instance / ${lane.state} / ${lane.recipe || 'no recipe'}`}</span>
            <h3>{lane.title}</h3>
            <span className="ra-spacer" />
            <button type="button" className="rf-chip nodrag nopan" onClick={(event) => { stop(event); openDoc(lane.slug); }}>Open loop</button>
            <button type="button" className="rf-chip nodrag nopan" onClick={(event) => { stop(event); onToggle(lane.slug); }}>Collapse</button>
          </div>
          <div className="rm-loopframe-meta">
            <StepRail step={lane.step} />
            <span>{`${lane.stepsMet}/${lane.stepsTotal} met`}</span>
            <span>{stepText(lane)}</span>
            {lane.assignee ? <span>{`@${lane.assignee}`}</span> : null}
            {isWaiting(lane) ? <span className="rm-loopcard-need">Needs you</span> : null}
          </div>
          {lane.step && !lane.step.met && lane.step.missing.length ? (
            <p className="rm-loopframe-missing">{`missing: ${lane.step.missing[0]}`}</p>
          ) : null}
        </header>

        <div className="rm-loopframe-body">
          <div className="rm-loopframe-col">
            <div className="rm-loopframe-label">Tasks</div>
            {lane.tasks.map((task) => {
              const node = nodes.get(task.slug);
              const goal = node?.parent ? nodes.get(node.parent) : undefined;
              const memberships = taskLoops(task.slug, lanes);
              const result = taskResult(lane, task.slug);
              const owner = canonicalLoop(task.slug, lanes);
              if (owner && owner.slug !== lane.slug) {
                return (
                  <div className="rm-loop-task shared" key={task.slug}>
                    <div className="rm-loop-task-top">
                      <span className="rm-loopframe-tag">Shared task</span>
                      <span className="rm-status">{task.status || task.state}</span>
                    </div>
                    <div className="rm-loop-task-line">{task.title}</div>
                    <button
                      type="button"
                      className="rf-chip nodrag nopan"
                      onClick={(event) => { stop(event); onToggle(owner.slug); }}
                    >
                      {`Open ${owner.title}`}
                    </button>
                  </div>
                );
              }
              return (
                <div className={cn('rm-loop-task', task.slug === selectedTask && 'selected')} key={task.slug}>
                  <div className="rm-loop-task-top">
                    <span className="rm-loopframe-tag">Task</span>
                    <span className="rm-status">{task.status || task.state}</span>
                  </div>
                  <button
                    type="button"
                    className="rm-loop-task-title nodrag nopan"
                    onClick={(event) => { stop(event); openDoc(task.slug); }}
                  >
                    {task.title}
                  </button>
                  <div className="rm-loop-task-line">
                    {goal ? <><b>goal:</b> {goal.title}</> : <><b>goal:</b> none</>}
                  </div>
                  <div className="rm-loop-task-line">
                    <b>result:</b>{' '}
                    {result
                      ? 'current result recorded'
                      : task.evidence === true
                        ? 'current result recorded'
                        : task.missing[0] ?? 'evidence open'}
                  </div>
                  <div className="rm-loop-task-chips">
                    <span className="rm-loopcard-chip">{`in ${memberships} loop${memberships === 1 ? '' : 's'}`}</span>
                    <span className="rm-loopcard-chip">{`${node?.attachments ?? 0} attached`}</span>
                  </div>
                </div>
              );
            })}
          </div>

          <div className="rm-loopframe-col">
            <div className="rm-loopframe-label">Artifacts</div>
            {lane.stepsDetail.map((step) => (
              <div className="rm-loop-artifacts" key={step.index}>
                <div className="rm-loop-artifact-step">
                  <b>{`${step.index} ${step.name || step.kind}`}</b>
                  <span>{step.met ? 'met' : 'open'}</span>
                </div>
                {step.files.length ? step.files.map((file, index) => (
                  <div className="rm-loop-artifact" key={`${step.index}:${index}:${file.slug ?? file.title}`}>
                    <span className="rm-loop-artifact-title" title={file.title}>{file.title}</span>
                    <span className="rm-loop-artifact-state">{file.state}</span>
                    {file.slug ? (
                      <button
                        type="button"
                        className="rf-chip nodrag nopan"
                        onClick={(event) => { stop(event); openDoc(file.slug!); }}
                      >
                        Open
                      </button>
                    ) : (
                      <span className="rm-loop-artifact-none">-</span>
                    )}
                  </div>
                )) : (
                  <div className="rm-loop-artifact">
                    <span className="rm-loop-artifact-title">none</span>
                    <span className="rm-loop-artifact-state">none</span>
                    <span className="rm-loop-artifact-none">-</span>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>

        {isWaiting(lane) ? (
          <footer className="rm-loopframe-foot">
            <span>{lane.step?.afterWork ? 'The work result is ready for your final review.' : 'This human step waits for your words.'}</span>
            <button
              type="button"
              className="rf-chip on nodrag nopan"
              onClick={(event) => { stop(event); onApprove(lane); }}
            >
              {lane.step?.afterWork ? 'Approve this result' : 'Approve this step'}
            </button>
          </footer>
        ) : null}
      </div>
      <Handle type="target" position={Position.Left} id="loop-in" isConnectable={false} />
      <Handle type="source" position={Position.Right} id="loop-out" isConnectable={false} />
    </article>
  );
});
