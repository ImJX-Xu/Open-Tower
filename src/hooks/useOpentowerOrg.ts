import { useEffect, useRef, useState } from 'react'

export interface OpentowerOrgDepartment {
    department_id: string
    name: string
    label: string
    owner: string
    agents: string[]
    agent_count: number
    workflow_count: number
    default_skill_id: string | null
}

export interface OpentowerCompanyPayload {
    mode: string
    repo_root: string
    company_root: string | null
    company_id: string
    org_version_id: string
    company: {
        name: string
        mode: string | null
        family: string | null
    }
    departments: OpentowerOrgDepartment[]
}

export interface OpentowerAgentEntry {
    agent_id: string
    departments: string[]
    owner_departments: string[]
    default_skill_ids: string[]
    handoff_skill_ids: string[]
    escalation_skill_ids: string[]
    workflow_ids: string[]
    workflow_count: number
    throughput: number
    quality_pass_rate: number
    evidence_completion_rate: number
    budget_burn: number
    handoff_quality: number
    confidence: number
    source_run_ids: string[]
}

export interface UseOpentowerOrgState {
    company: OpentowerCompanyPayload | null
    agents: OpentowerAgentEntry[]
    loading: boolean
    refreshing: boolean
    error: string | null
    refresh: () => Promise<void>
}

const DEFAULT_API_BASE = '/api'
const DEFAULT_POLL_MS = 30000

function resolveApiBase() {
    const value = (import.meta.env.VITE_OPENTOWER_API_BASE || DEFAULT_API_BASE).trim()
    return value.endsWith('/') ? value.slice(0, -1) : value
}

function companyRootParam() {
    const companyRoot = (import.meta.env.VITE_OPENTOWER_COMPANY_ROOT || '').trim()
    return companyRoot || null
}

function buildApiUrl(path: string) {
    const url = new URL(`${resolveApiBase()}${path}`, window.location.origin)
    const companyRoot = companyRootParam()
    if (companyRoot) {
        url.searchParams.set('company_root', companyRoot)
    }
    return url.toString()
}

export function useOpentowerOrg(): UseOpentowerOrgState {
    const [company, setCompany] = useState<OpentowerCompanyPayload | null>(null)
    const [agents, setAgents] = useState<OpentowerAgentEntry[]>([])
    const [loading, setLoading] = useState(true)
    const [refreshing, setRefreshing] = useState(false)
    const [error, setError] = useState<string | null>(null)
    const inFlightRef = useRef(false)
    const abortRef = useRef<AbortController | null>(null)
    const requestVersionRef = useRef(0)

    async function refresh(signal?: AbortSignal) {
        if (inFlightRef.current) {
            return
        }
        const requestVersion = ++requestVersionRef.current
        inFlightRef.current = true
        setRefreshing(true)
        if (!company && agents.length === 0) {
            setLoading(true)
        }
        try {
            const [companyResponse, agentsResponse] = await Promise.all([
                fetch(buildApiUrl('/company'), {
                    method: 'GET',
                    headers: { Accept: 'application/json' },
                    signal,
                }),
                fetch(buildApiUrl('/agents'), {
                    method: 'GET',
                    headers: { Accept: 'application/json' },
                    signal,
                }),
            ])
            if (!companyResponse.ok) {
                throw new Error(`company request failed: ${companyResponse.status}`)
            }
            if (!agentsResponse.ok) {
                throw new Error(`agents request failed: ${agentsResponse.status}`)
            }
            const companyPayload = (await companyResponse.json()) as OpentowerCompanyPayload
            const agentsPayload = (await agentsResponse.json()) as { entries?: OpentowerAgentEntry[] }
            if (signal?.aborted || requestVersion !== requestVersionRef.current) {
                return
            }
            setCompany(companyPayload)
            setAgents(Array.isArray(agentsPayload.entries) ? agentsPayload.entries : [])
            setError(null)
        } catch (err) {
            if (signal?.aborted || requestVersion !== requestVersionRef.current) {
                return
            }
            setError(err instanceof Error ? err.message : 'unknown org request error')
        } finally {
            if (requestVersion === requestVersionRef.current) {
                inFlightRef.current = false
                setRefreshing(false)
                setLoading(false)
            }
        }
    }

    useEffect(() => {
        const pollMs = Math.max(Number(import.meta.env.VITE_OPENTOWER_POLL_MS || DEFAULT_POLL_MS), 5000)

        const runRefresh = () => {
            if (inFlightRef.current) {
                return
            }
            const controller = new AbortController()
            abortRef.current = controller
            void refresh(controller.signal)
        }

        runRefresh()
        const timer = window.setInterval(runRefresh, pollMs)

        return () => {
            requestVersionRef.current += 1
            inFlightRef.current = false
            abortRef.current?.abort()
            window.clearInterval(timer)
        }
    }, [])

    return {
        company,
        agents,
        loading,
        refreshing,
        error,
        refresh: () => refresh(),
    }
}
