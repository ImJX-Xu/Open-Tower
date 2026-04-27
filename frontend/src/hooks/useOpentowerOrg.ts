import { useEffect, useRef, useState } from 'react'
import { apiJsonUrl, appendCompanyLocator, buildApiUrl } from '../api/client'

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

const DEFAULT_POLL_MS = 30000

function buildOrgApiUrl(path: string) {
    const url = buildApiUrl(path)
    appendCompanyLocator(url, { useDefaultCompanyRoot: true })
    return url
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
            const [companyPayload, agentsPayload] = await Promise.all([
                apiJsonUrl<OpentowerCompanyPayload>(buildOrgApiUrl('/company'), {
                    signal,
                    errorPrefix: 'company request failed',
                }),
                apiJsonUrl<{ entries?: OpentowerAgentEntry[] }>(buildOrgApiUrl('/agents'), {
                    signal,
                    errorPrefix: 'agents request failed',
                }),
            ])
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
