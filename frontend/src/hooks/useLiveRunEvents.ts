import { useEffect, useMemo, useRef, useState } from 'react'
import { fetchRunEventSnapshot, openRunEventStream } from '../api/liveRuns'
import type { LiveRunEvent, LiveRunTotals } from '../api/liveRuns'

export type LiveRunConnectionState = 'idle' | 'connecting' | 'streaming' | 'polling' | 'closed' | 'error'
export type LiveAgentStatus = 'queued' | 'working' | 'done' | 'failed' | 'idle'

export interface LiveAgentSummary {
    agentId: string
    displayName: string
    status: LiveAgentStatus
    model: string | null
    codeToolProfile: string | null
    allowedCodeTools: string[]
    tokenUsage: number
    tokenUsageKnown: boolean
    turnCount: number
    lastOutputPreview: string
    lastEventAt: string | null
    lastSequence: number
}

export interface UseLiveRunEventsState {
    activeRunId: string | null
    connectionState: LiveRunConnectionState
    status: string
    events: LiveRunEvent[]
    timeline: LiveRunEvent[]
    agents: LiveAgentSummary[]
    totals: LiveRunTotals
    error: string | null
}

const EMPTY_TOTALS: LiveRunTotals = {
    tokens: 0,
    token_usage_known: false,
    turns: 0,
    agents: 0,
}

const STREAM_EVENT_NAMES = [
    'dispatch_completed',
    'run_started',
    'turn_started',
    'tool_action_started',
    'tool_action_completed',
    'tool_action_failed',
    'turn_completed',
    'run_completed',
    'run_failed',
    'heartbeat',
]

function isTerminalStatus(status: string) {
    return status === 'completed' || status === 'failed'
}

function eventStatus(event: LiveRunEvent): LiveAgentStatus {
    if (event.event === 'turn_started') {
        return 'working'
    }
    if (event.event === 'tool_action_started' || event.event === 'tool_action_completed') {
        return 'working'
    }
    if (event.event === 'tool_action_failed') {
        return 'failed'
    }
    if (event.event === 'turn_completed') {
        return 'done'
    }
    if (event.event === 'run_failed') {
        return 'failed'
    }
    return 'idle'
}

function mergeEvents(current: LiveRunEvent[], incoming: LiveRunEvent[]) {
    const byKey = new Map<string, LiveRunEvent>()
    for (const event of current) {
        byKey.set(event.event_id || `${event.run_id}:${event.sequence}`, event)
    }
    for (const event of incoming) {
        byKey.set(event.event_id || `${event.run_id}:${event.sequence}`, event)
    }
    return [...byKey.values()].sort((left, right) => (left.sequence || 0) - (right.sequence || 0))
}

function deriveStatus(events: LiveRunEvent[], fallback: string) {
    const lastTerminal = [...events].reverse().find((event) => event.event === 'run_completed' || event.event === 'run_failed')
    if (lastTerminal?.status) {
        return lastTerminal.status
    }
    const lastStatus = [...events].reverse().find((event) => event.status)?.status
    return lastStatus || fallback
}

function deriveTotals(events: LiveRunEvent[]): LiveRunTotals {
    const agentIds = new Set<string>()
    let tokens = 0
    let tokenUsageKnown = false
    let turns = 0
    for (const event of events) {
        if (event.agent_id) {
            agentIds.add(event.agent_id)
        }
        if (event.event === 'turn_completed') {
            turns += 1
        }
        if (typeof event.token_delta === 'number') {
            tokens += event.token_delta
            tokenUsageKnown = true
        }
    }
    return {
        tokens,
        token_usage_known: tokenUsageKnown,
        turns,
        agents: agentIds.size,
    }
}

function deriveAgents(events: LiveRunEvent[]): LiveAgentSummary[] {
    const agents = new Map<string, LiveAgentSummary>()
    for (const event of events) {
        const agentId = event.agent_id?.trim()
        if (!agentId) {
            continue
        }
        const current = agents.get(agentId) ?? {
            agentId,
            displayName: event.display_name || agentId,
            status: 'queued' as LiveAgentStatus,
            model: null,
            codeToolProfile: null,
            allowedCodeTools: [],
            tokenUsage: 0,
            tokenUsageKnown: false,
            turnCount: 0,
            lastOutputPreview: '',
            lastEventAt: null,
            lastSequence: 0,
        }
        const status = eventStatus(event)
        current.displayName = event.display_name || current.displayName
        current.model = event.model || current.model
        current.codeToolProfile = event.code_tool_profile || current.codeToolProfile
        current.allowedCodeTools = event.allowed_code_tools?.length ? event.allowed_code_tools : current.allowedCodeTools
        current.lastEventAt = event.timestamp_utc || current.lastEventAt
        current.lastSequence = Math.max(current.lastSequence, event.sequence || 0)
        if (status !== 'idle') {
            current.status = status
        }
        if (event.event === 'turn_completed') {
            current.turnCount += 1
        }
        if (typeof event.token_delta === 'number') {
            current.tokenUsage += event.token_delta
            current.tokenUsageKnown = true
        }
        if (event.output_preview) {
            current.lastOutputPreview = event.output_preview
        }
        agents.set(agentId, current)
    }
    return [...agents.values()].sort((left, right) => right.lastSequence - left.lastSequence)
}

export function useLiveRunEvents(runId: string | null, companyRoot?: string | null): UseLiveRunEventsState {
    const [connectionState, setConnectionState] = useState<LiveRunConnectionState>('idle')
    const [status, setStatus] = useState('idle')
    const [events, setEvents] = useState<LiveRunEvent[]>([])
    const [error, setError] = useState<string | null>(null)
    const terminalRef = useRef(false)

    useEffect(() => {
        terminalRef.current = false
        setEvents([])
        setError(null)
        setStatus(runId ? 'loading' : 'idle')
        setConnectionState(runId ? 'connecting' : 'idle')
        if (!runId) {
            return
        }

        let disposed = false
        let eventSource: EventSource | null = null
        let pollTimer: number | null = null

        const applySnapshot = async () => {
            try {
                const snapshot = await fetchRunEventSnapshot(runId, companyRoot)
                if (disposed) {
                    return
                }
                setEvents((current) => mergeEvents(current, snapshot.events || []))
                setStatus(snapshot.status || 'running')
                terminalRef.current = isTerminalStatus(snapshot.status)
                setError(null)
            } catch (err) {
                if (disposed) {
                    return
                }
                setError(err instanceof Error ? err.message : 'snapshot error')
                setConnectionState('error')
            }
        }

        const startPolling = () => {
            if (disposed || pollTimer !== null) {
                return
            }
            setConnectionState('polling')
            void applySnapshot()
            pollTimer = window.setInterval(() => {
                if (terminalRef.current) {
                    if (pollTimer !== null) {
                        window.clearInterval(pollTimer)
                        pollTimer = null
                    }
                    setConnectionState('closed')
                    return
                }
                void applySnapshot()
            }, 2000)
        }

        const handleEvent = (message: MessageEvent<string>) => {
            try {
                const event = JSON.parse(message.data) as LiveRunEvent
                if (disposed) {
                    return
                }
                if (event.event !== 'heartbeat') {
                    setEvents((current) => mergeEvents(current, [event]))
                }
                setStatus(event.status || 'running')
                if (event.event === 'run_completed' || event.event === 'run_failed') {
                    terminalRef.current = true
                    eventSource?.close()
                    setConnectionState('closed')
                }
            } catch (err) {
                if (!disposed) {
                    setError(err instanceof Error ? err.message : 'event parse error')
                }
            }
        }

        void applySnapshot().then(() => {
            if (disposed || terminalRef.current) {
                if (terminalRef.current) {
                    setConnectionState('closed')
                }
                return
            }
            if (!('EventSource' in window)) {
                startPolling()
                return
            }
            try {
                eventSource = openRunEventStream(runId, companyRoot)
                eventSource.onopen = () => {
                    if (!disposed) {
                        setConnectionState('streaming')
                        setError(null)
                    }
                }
                eventSource.onerror = () => {
                    eventSource?.close()
                    if (!disposed && !terminalRef.current) {
                        startPolling()
                    }
                }
                for (const eventName of STREAM_EVENT_NAMES) {
                    eventSource.addEventListener(eventName, handleEvent as EventListener)
                }
            } catch (err) {
                if (!disposed) {
                    setError(err instanceof Error ? err.message : 'event stream error')
                    startPolling()
                }
            }
        })

        return () => {
            disposed = true
            eventSource?.close()
            if (pollTimer !== null) {
                window.clearInterval(pollTimer)
            }
        }
    }, [runId, companyRoot])

    const derivedStatus = useMemo(() => deriveStatus(events, status), [events, status])
    const totals = useMemo(() => deriveTotals(events), [events])
    const agents = useMemo(() => deriveAgents(events), [events])
    const timeline = useMemo(() => events.filter((event) => event.event !== 'heartbeat').slice(-24), [events])

    return {
        activeRunId: runId,
        connectionState,
        status: derivedStatus,
        events,
        timeline,
        agents,
        totals: totals.token_usage_known || totals.turns || totals.agents ? totals : EMPTY_TOTALS,
        error,
    }
}
