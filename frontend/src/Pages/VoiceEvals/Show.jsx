import {
  ArrowLeftIcon,
  CheckCircleIcon,
  ExclamationTriangleIcon,
  BeakerIcon,
  MicrophoneIcon,
  SpeakerWaveIcon,
  XCircleIcon,
} from '@heroicons/react/24/outline';
import React, { useState, useEffect, useRef } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';

import { PageHeader } from '@/Components';
import axios from '@/lib/axios';
import VoiceEvalApiService from '@/Services/VoiceEvalApiService';
import { showError, showSuccess } from '@/Utils/notifications';

import GoldenLabelPanel from '@/Components/Eval/GoldenLabelPanel';
import { CriteriaChecklist, LayerFindings, Metric } from '@/Components/Eval/EvalFindings';

const CHANNEL_LABELS = {
  plivo: 'Phone (Plivo)',
  whatsapp: 'WhatsApp',
  playground: 'Playground',
  chatsdk: 'Chat SDK',
};

function formatDuration(seconds) {
  if (seconds == null) return '—';
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return mins ? `${mins}m ${secs}s` : `${secs}s`;
}

// The turns are already in the payload, so unlike the chat transcript there is nothing to
// page in — a jump only has to scroll.
function Transcript({ turns, findingsByTurn, activeTurn, itemRefs }) {
  if (turns.length === 0) {
    return (
      <div className="py-10 text-center text-sm text-(--text-secondary)">
        No transcript — this call has not been evaluated yet.
      </div>
    );
  }
  return (
    <div className="flex flex-col">
      {turns.map((turn) => {
        const findings = findingsByTurn.get(turn.turn) || [];
        const isCustomer = turn.role === 'user';
        return (
          <div
            key={turn.turn}
            ref={(el) => {
              if (el) itemRefs.current.set(turn.turn, el);
              else itemRefs.current.delete(turn.turn);
            }}
            className={`flex mb-3 ${isCustomer ? 'justify-start' : 'justify-end'} ${
              turn.turn === activeTurn
                ? 'rounded-2xl ring-2 ring-comforting-light-red/60 transition-shadow'
                : ''
            }`}
          >
            <div className="max-w-[85%] min-w-0">
              <div
                className={`rounded-2xl border px-4 py-3 ${
                  findings.length
                    ? 'border-comforting-light-red/40 bg-comforting-light-red/5'
                    : 'border-(--border-default) bg-(--bg-primary)'
                }`}
              >
                <div className="text-xs text-(--text-secondary) mb-1">
                  {turn.turn}. {isCustomer ? 'Customer' : 'Agent'}
                </div>
                <div className="text-sm whitespace-pre-wrap">{turn.content}</div>
                {findings.map((finding, i) => (
                  <div
                    key={i}
                    className="mt-2 flex items-start gap-2 text-sm text-comforting-light-red"
                  >
                    <ExclamationTriangleIcon className="h-4 w-4 shrink-0 mt-0.5" />
                    <span>{finding.message}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

// The recording the judge heard, streamed from the demo backend. Fetched as a blob so the
// player works whatever origin the API is served from, and a missing file shows a message
// instead of a dead control.
function RecordingPlayer({ callId, hasRecording }) {
  const [src, setSrc] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!hasRecording) return undefined;
    let objectUrl = null;
    let active = true;
    axios
      .get(`/api/v1/voice-evals/recordings/${encodeURIComponent(callId)}`, { responseType: 'blob' })
      .then((response) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(response.data);
        setSrc(objectUrl);
      })
      .catch(() => active && setFailed(true));
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [callId, hasRecording]);

  return (
    <div className="rounded-2xl border border-(--border-default) bg-(--bg-primary) shadow-sm px-6 py-4 mb-5">
      <div className="flex items-center gap-2 mb-2">
        <SpeakerWaveIcon className="h-5 w-5 text-(--text-secondary)" />
        <h3 className="text-base font-semibold">Recording</h3>
      </div>
      {!hasRecording || failed ? (
        <p className="text-sm text-(--text-secondary)">
          {hasRecording ? 'The recording file could not be loaded.' : 'This call has no recording.'}
        </p>
      ) : src ? (
        // eslint-disable-next-line jsx-a11y/media-has-caption
        <audio controls src={src} className="w-full" data-test-id="voice-eval-audio" />
      ) : (
        <p className="text-sm text-(--text-secondary)">Loading recording…</p>
      )}
    </div>
  );
}

export default function VoiceEvalsShow() {
  const { callId } = useParams();
  const navigate = useNavigate();
  const [promoting, setPromoting] = useState(false);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [jumpTo, setJumpTo] = useState(null);
  const itemRefs = useRef(new Map());
  const activeTurn = jumpTo?.turn ?? null;

  // Re-key each jump so clicking the same turn twice scrolls to it again.
  const jump = (turn) => turn != null && setJumpTo({ turn, key: Date.now() });

  useEffect(() => {
    let active = true;
    (async () => {
      setLoading(true);
      try {
        const result = await VoiceEvalApiService.get(callId);
        if (active) setData(result);
      } catch (error) {
        showError('Failed to load voice eval', error);
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [callId]);

  useEffect(() => {
    if (!activeTurn) return;
    const el = itemRefs.current.get(activeTurn);
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }, [jumpTo, activeTurn]);

  if (loading) {
    return (
      <div className="main-content">
        <div className="content-wrapper py-10 text-center text-(--text-secondary)">Loading…</div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="main-content">
        <div className="content-wrapper py-10 text-center text-(--text-secondary)">
          Voice eval not found.
        </div>
      </div>
    );
  }

  const { call, transcript } = data;
  const verdict = data.judge_verdict ?? {};
  const judgeErrors = Array.isArray(verdict.errors) ? verdict.errors : [];
  // Notes from a judge that passed are not issues.
  const issueCount = verdict.pass === false ? judgeErrors.length : 0;
  // A call that could not be evaluated carries an error and no verdict — never a failure.
  const unevaluated = Boolean(call.error) || !call.evaluated;
  const failed = !unevaluated && !call.passed;

  const promote = async () => {
    setPromoting(true);
    try {
      const { created } = await VoiceEvalApiService.promote(callId);
      showSuccess(created ? 'Added as a test case.' : 'This call is already a test case.');
      navigate('/admin/simulation');
    } catch (error) {
      showError(error?.response?.data?.detail || 'Failed to promote the call', error);
    } finally {
      setPromoting(false);
    }
  };

  const findingsByTurn = new Map();
  judgeErrors.forEach((finding) => {
    if (finding.turn == null) return;
    findingsByTurn.set(finding.turn, [...(findingsByTurn.get(finding.turn) || []), finding]);
  });

  return (
    <div className="main-content">
      <div className="pb-6">
        <PageHeader
          title="Voice Eval"
          actions={
            <div className="flex gap-2">
              {!unevaluated && (
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={promoting}
                  title="Replay what the customer said against a new agent version, and keep the link to this call"
                  onClick={promote}
                >
                  <BeakerIcon className="h-4 w-4" />
                  {promoting ? 'Adding…' : 'Promote to test case'}
                </button>
              )}
              <Link to="/admin/voice-evals" className="btn-secondary">
                <ArrowLeftIcon className="h-4 w-4" />
                Back
              </Link>
            </div>
          }
        />

        {/* ── Verdict card ───────────────────────────────────────── */}
        <div className="rounded-2xl border border-(--border-default) bg-(--bg-primary) shadow-sm p-6 mb-5">
          <div className="flex flex-wrap items-start justify-between gap-4 pb-5 mb-5 border-b border-(--border-default)">
            <div className="flex items-center gap-4 min-w-0">
              <span
                className={`grid place-items-center h-14 w-14 rounded-2xl shrink-0 ${
                  unevaluated
                    ? 'bg-tangerine/10 text-tangerine'
                    : failed
                      ? 'bg-comforting-light-red/10 text-comforting-light-red'
                      : 'bg-irish-spring/15 text-dark-ocean-green'
                }`}
              >
                {unevaluated ? (
                  <ExclamationTriangleIcon className="h-8 w-8" />
                ) : failed ? (
                  <XCircleIcon className="h-8 w-8" />
                ) : (
                  <CheckCircleIcon className="h-8 w-8" />
                )}
              </span>
              <div className="min-w-0">
                <div
                  className={`text-2xl font-semibold leading-tight ${
                    unevaluated
                      ? 'text-tangerine'
                      : failed
                        ? 'text-comforting-light-red'
                        : 'text-dark-ocean-green'
                  }`}
                >
                  {unevaluated ? 'Not evaluated' : call.passed ? 'Passed' : 'Failed'}
                </div>
                <div className="flex items-center gap-2 mt-0.5">
                  <span className="text-sm text-(--text-secondary) truncate">
                    {call.customer_label ?? call.caller_id ?? call.call_id}
                  </span>
                  <span className="shrink-0 rounded-full bg-(--bg-secondary) px-2 py-0.5 text-xs font-medium text-(--text-secondary)">
                    {CHANNEL_LABELS[call.channel] ?? call.channel}
                  </span>
                </div>
              </div>
            </div>
            <div className="text-xs text-(--text-secondary) sm:text-right">
              <div className="font-mono break-all">{call.call_id}</div>
              <div className="mt-0.5">{call.started_at ?? '—'}</div>
            </div>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <Metric label="Turns" value={transcript.length} />
            <Metric label="Duration" value={formatDuration(call.duration_seconds)} />
            <Metric
              label="Issues"
              value={issueCount}
              valueClass={issueCount ? 'text-comforting-light-red' : ''}
            />
            <Metric label="Judge model" value={data.judge_model ?? '—'} small />
          </div>

          {call.error && (
            <div className="mt-5 flex items-start gap-2 rounded-xl border border-tangerine/30 bg-tangerine/5 px-4 py-3 text-sm">
              <ExclamationTriangleIcon className="h-5 w-5 shrink-0 text-tangerine" />
              <span>{call.error}</span>
            </div>
          )}

          {/* Voice has one layer today — deterministic and tool rules for calls come later. */}
          <div className="mt-5">
            <LayerFindings
              title="LLM judge"
              ranAt={call.evaluated_at}
              errors={judgeErrors}
              passed={verdict.pass === true}
              onJump={jump}
            />
            <CriteriaChecklist criteria={verdict.criteria} onJump={jump} />
            {call.has_recording && <GoldenLabelPanel callId={call.call_id} criteria={verdict.criteria} />}
          </div>
        </div>

        <RecordingPlayer callId={call.call_id} hasRecording={call.has_recording} />

        {/* ── Transcript card ────────────────────────────────────── */}
        <div className="rounded-2xl border border-(--border-default) bg-(--bg-primary) shadow-sm overflow-hidden">
          <div className="flex items-center justify-between px-6 py-4 border-b border-(--border-default)">
            <div className="flex items-center gap-2">
              <MicrophoneIcon className="h-5 w-5 text-(--text-secondary)" />
              <h3 className="text-base font-semibold">Transcript</h3>
            </div>
            <span className="rounded-full bg-(--bg-secondary) px-2.5 py-0.5 text-xs font-medium">
              {transcript.length} turns
            </span>
          </div>
          <div className="max-h-[34rem] overflow-y-auto bg-(--bg-tertiary) px-5 py-4">
            <Transcript
              turns={transcript}
              findingsByTurn={findingsByTurn}
              activeTurn={activeTurn}
              itemRefs={itemRefs}
            />
          </div>
        </div>
      </div>
    </div>
  );
}
