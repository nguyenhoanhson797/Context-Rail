/* The one place a human records consent from the map: the loop lane's human
   step opens this confirm dialog, the human types their exact words, and the
   gateway writes the consent. Nothing is pre-filled or auto-generated. */
import { useEffect, useRef, useState } from 'react';
import { X } from '../icons';
import { object, rows, text, type Data } from '../contracts';
import { useModalFocus, useOverlayEscape } from '../overlays';
import { stepText, type LoopLane } from './loop-model';

interface ResultFile {
  id: string;
  title: string;
  digest: string;
}

export interface LoopApprovalProps {
  lane: LoopLane;
  read: (tool: string, args?: Record<string, string>) => Promise<Data>;
  mutate: (tool: string, args: Record<string, unknown>) => Promise<Data>;
  onClose: () => void;
  onRecorded: () => void;
}

export function LoopApproval({ lane, read, mutate, onClose, onRecorded }: LoopApprovalProps) {
  const ref = useRef<HTMLDivElement>(null);
  useOverlayEscape(30, onClose);
  useModalFocus(ref, '[data-first]');
  const step = lane.step;
  const afterWork = step?.afterWork === true;
  const [etag, setEtag] = useState('');
  const [results, setResults] = useState<ResultFile[]>([]);
  const [signer, setSigner] = useState('human');
  const [words, setWords] = useState('');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    let live = true;
    const load = async () => {
      setLoading(true);
      setLoadError('');
      try {
        const shown = await read('show', { slug: lane.slug });
        const loopEtag = text(object(object(shown).doc).etag);
        if (!loopEtag) throw new Error('the loop read did not return its etag');
        const found: ResultFile[] = [];
        if (afterWork) {
          for (const task of lane.tasks) {
            const scoped = await read('map', { item: task.slug });
            for (const row of rows(object(scoped).attachments)) {
              if (text(row.preset) !== 'result') continue;
              const id = text(row.slug);
              if (!id || found.some((entry) => entry.id === id)) continue;
              const detail = await read('show', { slug: id });
              const doc = object(object(detail).doc);
              found.push({ id, title: text(row.title, id), digest: text(doc.digest) });
            }
          }
        }
        if (!live) return;
        setEtag(loopEtag);
        setResults(found);
      } catch (failure) {
        if (live) setLoadError(failure instanceof Error ? failure.message : String(failure));
      } finally {
        if (live) setLoading(false);
      }
    };
    void load();
    return () => { live = false; };
  }, [afterWork, lane, read]);

  const missingResults = afterWork && !results.length;
  const ready = !!etag && !!words.trim() && !!signer.trim() && !loading && !busy && !missingResults;

  async function record() {
    if (!ready || !step) return;
    setBusy(true);
    setError('');
    try {
      await mutate('consent', {
        item: lane.slug,
        on_behalf_of: signer.trim(),
        text: words.trim(),
        expect: etag,
        step: step.name || step.kind,
        ...(afterWork ? { result: results.map((entry) => entry.id) } : {}),
      });
      onRecorded();
      onClose();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
      setBusy(false);
    }
  }

  return (
    <>
      <div className="scrim" style={{ zIndex: 70 }} onClick={onClose} />
      <div className="modal-wrap" style={{ zIndex: 71 }} onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}>
        <div className="modal" ref={ref} role="dialog" aria-modal="true" aria-labelledby="loop-approve-title" tabIndex={-1} data-focus-scope="loop-approve">
          <div className="modal-h">
            <h2 id="loop-approve-title">{afterWork ? 'Approve this result?' : `Approve step '${step?.name || step?.kind || 'human'}'?`}</h2>
            <button type="button" className="ibtn" aria-label="Close" onClick={onClose}><X size={16} strokeWidth={1.8} /></button>
          </div>
          <div className="modal-b">
            <div className="rm-approve-summary">
              <b>{lane.title}</b>
              <span>{stepText(lane)}</span>
              {step && !step.met && step.missing[0] ? <em>{step.missing[0]}</em> : null}
            </div>

            {loading ? <p className="faint">Reading the loop and its current result...</p> : null}
            {loadError ? <p role="alert" className="rm-approve-error">{loadError}</p> : null}

            {afterWork ? (
              <div className="rm-approve-results">
                <span className="rm-approve-label">Current result</span>
                {results.length ? results.map((entry) => (
                  <div className="rm-approve-result" key={entry.id}>
                    <b>{entry.title}</b>
                    <code>{entry.id}</code>
                    <span>{entry.digest ? `body ${entry.digest.slice(0, 16)}...` : 'digest unavailable'}</span>
                  </div>
                )) : <p className="rm-approve-error">No current completed result to approve. Record the work result first.</p>}
              </div>
            ) : null}

            <label className="rm-approve-field">
              <span>Your name</span>
              <input className="input" data-first value={signer} onChange={(event) => setSigner(event.target.value)} autoComplete="name" />
            </label>
            <label className="rm-approve-field">
              <span>Your exact words</span>
              <textarea
                className="input rm-approve-words"
                rows={4}
                value={words}
                onChange={(event) => setWords(event.target.value)}
                placeholder="Type the approval in your own words; it is recorded verbatim."
              />
            </label>
            {step && !step.met && step.missing.length ? (
              <p className="rm-approve-gate">Engine gate: {step.missing[0]}</p>
            ) : null}
            <p className="faint rm-approve-note">No words, no approval. Record approval writes one consent record with exactly what you typed.</p>
            {error ? <p role="alert" className="rm-approve-error">{error}</p> : null}
          </div>
          <div className="modal-f">
            <span className="sp" />
            <button type="button" className="btn btn-secondary" onClick={onClose}>Cancel</button>
            <button type="button" className="btn btn-primary" disabled={!ready} onClick={() => void record()}>
              {busy ? 'Recording...' : 'Record approval'}
            </button>
          </div>
        </div>
      </div>
    </>
  );
}
