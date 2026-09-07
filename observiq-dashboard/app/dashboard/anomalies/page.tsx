'use client'

import { useCallback, useEffect, useMemo, useState } from 'react'
import { AlertTriangle, CheckCircle, Loader2, Sparkles } from 'lucide-react'

import { useTraces } from '@/hooks/useTraces'
import { analyzeAnomalies, getAnomalies, resolveAnomaly } from '@/lib/api'
import { Anomaly, AnomalySeverity } from '@/lib/types'

// How long to keep polling for results after kicking off an analysis.
const POLL_INTERVAL_MS = 3000
const POLL_ATTEMPTS = 10

const SEVERITY_STYLES: Record<AnomalySeverity, string> = {
  high: 'bg-danger/10 text-danger border-danger/20',
  medium: 'bg-accent/10 text-accent border-accent/20',
  low: 'bg-primary/10 text-primary border-primary/20'
}

export default function AnomaliesPage() {
  const [apiKey, setApiKey] = useState<string | null>(null)
  const [detected, setDetected] = useState<Anomaly[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [isAnalyzing, setIsAnalyzing] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const { traces, isLoading: tracesLoading } = useTraces(apiKey)

  useEffect(() => {
    setApiKey(localStorage.getItem('oiq_api_key'))
  }, [])

  const load = useCallback(async () => {
    if (!apiKey) return
    try {
      const data = await getAnomalies(apiKey)
      setDetected(data.anomalies)
      setError(null)
    } catch {
      // The threshold list below still renders, so a failure here is not fatal.
      setError('Could not load detected anomalies')
    } finally {
      setIsLoading(false)
    }
  }, [apiKey])

  useEffect(() => {
    if (apiKey) load()
  }, [apiKey, load])

  async function handleAnalyze() {
    if (!apiKey) return

    setIsAnalyzing(true)
    setError(null)

    try {
      await analyzeAnomalies(apiKey)

      // Detection runs in the background, so poll until results land.
      for (let i = 0; i < POLL_ATTEMPTS; i++) {
        await new Promise(r => setTimeout(r, POLL_INTERVAL_MS))
        const data = await getAnomalies(apiKey)
        if (data.anomalies.length > detected.length) {
          setDetected(data.anomalies)
          break
        }
        setDetected(data.anomalies)
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Analysis failed')
    } finally {
      setIsAnalyzing(false)
    }
  }

  async function handleResolve(id: string) {
    if (!apiKey) return
    setDetected(prev => prev.filter(a => a.id !== id))
    try {
      await resolveAnomaly(apiKey, id)
    } catch {
      load() // put it back if the server disagreed
    }
  }

  // Threshold rules, computed client-side. These are immediate and always
  // available; the LLM pass above is what finds patterns rules don't cover.
  const flagged = useMemo(
    () =>
      traces
        .filter(t => t.status === 'error' || t.latency_ms > 3000)
        .map(t => ({
          ...t,
          kind: t.status === 'error' ? 'ERROR' : 'SLOW',
          reason:
            t.status === 'error'
              ? t.error_message || 'Unknown error'
              : `High latency: ${t.latency_ms}ms`
        })),
    [traces]
  )

  if (isLoading && tracesLoading) {
    return (
      <div className="p-8">
        <div className="bg-card border border-border rounded-xl p-12 text-center">
          <div className="w-10 h-10 border-2 border-primary border-t-transparent rounded-full animate-spin mx-auto mb-4" />
          <p className="text-muted">Loading anomalies...</p>
        </div>
      </div>
    )
  }

  return (
    <div className="p-8 animate-in">
      <div className="mb-8 flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h1 className="text-2xl font-bold text-ivory">Anomalies</h1>
          <p className="text-soft text-sm mt-1">
            Threshold alerts, plus AI analysis of your recent traces
          </p>
        </div>

        <button
          onClick={handleAnalyze}
          disabled={isAnalyzing || !apiKey}
          className="flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium
                     bg-primary/10 text-primary border border-primary/20
                     hover:bg-primary/20 disabled:opacity-50 disabled:cursor-not-allowed
                     transition-colors"
        >
          {isAnalyzing ? (
            <>
              <Loader2 className="w-4 h-4 animate-spin" />
              Analyzing...
            </>
          ) : (
            <>
              <Sparkles className="w-4 h-4" />
              Run AI analysis
            </>
          )}
        </button>
      </div>

      {error && (
        <div className="mb-6 bg-danger/5 border border-danger/20 rounded-xl p-4 text-sm text-danger">
          {error}
        </div>
      )}

      {/* AI-detected anomalies */}
      <section className="mb-10">
        <h2 className="text-sm font-semibold text-soft uppercase tracking-wide mb-3">
          AI detected
        </h2>

        {detected.length === 0 ? (
          <div className="bg-card border border-border rounded-xl p-8 text-center">
            <Sparkles className="w-10 h-10 text-primary mx-auto mb-3 opacity-40" />
            <p className="text-muted text-sm">
              No AI-detected anomalies yet — run an analysis to scan your recent traces.
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            {detected.map(anomaly => (
              <div
                key={anomaly.id}
                className="bg-card border border-border rounded-xl p-4 flex items-start gap-4
                           hover:border-primary/30 transition-colors"
              >
                <AlertTriangle className="w-5 h-5 text-accent mt-0.5 flex-shrink-0" />

                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-3 mb-2 flex-wrap">
                    <span
                      className={`text-xs font-semibold px-2 py-0.5 rounded border uppercase
                                  ${SEVERITY_STYLES[anomaly.severity] ?? SEVERITY_STYLES.medium}`}
                    >
                      {anomaly.severity}
                    </span>
                    <h3 className="text-sm font-medium text-ivory">{anomaly.title}</h3>
                    <span className="text-xs text-muted">
                      {new Date(anomaly.created_at).toLocaleString()}
                    </span>
                  </div>

                  <p className="text-sm text-soft">{anomaly.description}</p>

                  {anomaly.affected_trace_ids?.length > 0 && (
                    <p className="text-xs text-muted mt-1">
                      {anomaly.affected_trace_ids.length} trace
                      {anomaly.affected_trace_ids.length === 1 ? '' : 's'} affected
                    </p>
                  )}
                </div>

                <button
                  onClick={() => handleResolve(anomaly.id)}
                  className="text-xs text-muted hover:text-primary transition-colors flex-shrink-0"
                >
                  Resolve
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Threshold-based flags */}
      <section>
        <h2 className="text-sm font-semibold text-soft uppercase tracking-wide mb-3">
          Errors &amp; slow calls
        </h2>

        {flagged.length === 0 ? (
          <div className="bg-card border border-border rounded-xl p-12 text-center">
            <CheckCircle className="w-16 h-16 text-primary mx-auto mb-4 opacity-40" />
            <h3 className="text-lg font-semibold text-ivory mb-2">All systems healthy</h3>
            <p className="text-muted text-sm">No errors or slow calls in your recent traces</p>
          </div>
        ) : (
          <div className="space-y-3">
            {flagged.map(trace => (
              <div
                key={trace.id}
                className="bg-card border border-danger/20 rounded-xl p-4 flex items-start gap-4
                           hover:border-danger/40 transition-colors"
              >
                <AlertTriangle className="w-5 h-5 text-danger mt-0.5 flex-shrink-0" />

                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-3 mb-2 flex-wrap">
                    <span
                      className={`text-xs font-semibold px-2 py-0.5 rounded border
                        ${
                          trace.kind === 'ERROR'
                            ? 'bg-danger/10 text-danger border-danger/20'
                            : 'bg-accent/10 text-accent border-accent/20'
                        }`}
                    >
                      {trace.kind}
                    </span>
                    <h3 className="text-sm font-medium text-ivory">{trace.model}</h3>
                    <span className="text-xs text-muted">
                      {new Date(trace.created_at).toLocaleString()}
                    </span>
                  </div>

                  <p className="text-sm text-soft mb-1">{trace.reason}</p>

                  {trace.feature_name && (
                    <span className="text-xs text-muted">Feature: {trace.feature_name}</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}
