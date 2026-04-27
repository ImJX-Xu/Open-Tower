import { useEffect, useRef, useState } from 'react'

export interface OpentowerCompany {
    name: string
    mode: string | null
    family: string | null
}

export interface OpentowerDepartment {
    department_id: string
    name: string
    label: string
    owner: string
    agent_count: number
    workflow_count: number
    run_count: number
    active_run_count: number
    artifact_count: number
    incident_count: number
    latest_run_id: string | null
}

export interface OpentowerRun {
    run_id: string
    department: string
    department_name: string
    skill_id: string
    phase: string
    completion_state: string
    review_status: string
    created_at_utc: string
    updated_at_utc: string
    artifact_count: number
    incident_count: number
    agent_ids: string[]
    turn_count: number
    token_usage: number
}

export interface OpentowerScorecard {
    scope_id: string
    scope_type: string
    throughput: number
    quality_pass_rate: number
    evidence_completion_rate: number
    budget_burn: number
    handoff_quality: number
    confidence: number
    matched_run_count: number
}

export interface OpentowerOverview {
    status: string
    mode: string
    repo_root: string
    company_root: string | null
    company_id: string
    org_version_id: string
    generated_at_utc: string | null
    company: OpentowerCompany
    departments: OpentowerDepartment[]
    workflows: {
        count: number
        by_phase: Record<string, number>
    }
    latest_runs: OpentowerRun[]
    performance: {
        company: OpentowerScorecard | null
        top_agents: OpentowerScorecard[]
    }
    artifacts: {
        count: number
        by_type: Record<string, number>
    }
    incidents: {
        count: number
        open_count: number
    }
    budget: {
        blocking_count: number
        resources: Array<{
            resource_type: string
            state: string
            current_usage: number
            limit: number
            policy_tier: string
        }>
    }
    counts: {
        departments: number
        workflows: number
        agents: number
        runs: number
        artifacts: number
        incidents: number
    }
}

export interface UseOpentowerSnapshotState {
    snapshot: OpentowerOverview | null
    loading: boolean
    refreshing: boolean
    error: string | null
    lastSyncedAt: number | null
    refresh: () => Promise<void>
}

const DEFAULT_API_BASE = '/api'
const DEFAULT_POLL_MS = 8000

function resolveApiBase() {
    const value = (import.meta.env.VITE_OPENTOWER_API_BASE || DEFAULT_API_BASE).trim()
    return value.endsWith('/') ? value.slice(0, -1) : value
}

function buildOverviewUrl() {
    const url = new URL(`${resolveApiBase()}/overview`, window.location.origin)
    const companyRoot = (import.meta.env.VITE_OPENTOWER_COMPANY_ROOT || '').trim()
    if (companyRoot) {
        url.searchParams.set('company_root', companyRoot)
    }
    url.searchParams.set('limit', '5')
    return url.toString()
}

export function useOpentowerSnapshot(): UseOpentowerSnapshotState {
    const [snapshot, setSnapshot] = useState<OpentowerOverview | null>(null)
    const [loading, setLoading] = useState(true)
    const [refreshing, setRefreshing] = useState(false)
    const [error, setError] = useState<string | null>(null)
    const [lastSyncedAt, setLastSyncedAt] = useState<number | null>(null)
    const inFlightRef = useRef(false)
    const hasSnapshotRef = useRef(false)
    const abortRef = useRef<AbortController | null>(null)
    const requestVersionRef = useRef(0)

    async function refresh(signal?: AbortSignal) {
        if (inFlightRef.current) {
            return
        }
        const requestVersion = ++requestVersionRef.current
        inFlightRef.current = true
        setRefreshing(true)
        if (!hasSnapshotRef.current) {
            setLoading(true)
        }
        try {
            const response = await fetch(buildOverviewUrl(), {
                method: 'GET',
                headers: {
                    Accept: 'application/json',
                },
                signal,
            })
            if (!response.ok) {
                throw new Error(`overview request failed: ${response.status}`)
            }
            const payload = (await response.json()) as OpentowerOverview
            if (signal?.aborted || requestVersion !== requestVersionRef.current) {
                return
            }
            setSnapshot(payload)
            setLastSyncedAt(Date.now())
            hasSnapshotRef.current = true
            setError(null)
        } catch (err) {
            if (signal?.aborted || requestVersion !== requestVersionRef.current) {
                return
            }
            const message = err instanceof Error ? err.message : 'unknown snapshot error'
            setError(message)
        } finally {
            if (requestVersion === requestVersionRef.current) {
                inFlightRef.current = false
                setRefreshing(false)
                setLoading(false)
            }
        }
    }

    useEffect(() => {
        const pollMs = Math.max(Number(import.meta.env.VITE_OPENTOWER_POLL_MS || DEFAULT_POLL_MS), 2000)

        const runRefresh = () => {
            if (inFlightRef.current) {
                return
            }
            const controller = new AbortController()
            abortRef.current = controller
            void refresh(controller.signal)
        }

        runRefresh()

        const timer = window.setInterval(() => {
            runRefresh()
        }, pollMs)

        return () => {
            requestVersionRef.current += 1
            inFlightRef.current = false
            abortRef.current?.abort()
            window.clearInterval(timer)
        }
    }, [])

    return {
        snapshot,
        loading,
        refreshing,
        error,
        lastSyncedAt,
        refresh: () => refresh(),
    }
}
