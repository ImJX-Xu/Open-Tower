import { apiJson, apiJsonUrl, appendCompanyLocator, bodyWithCompanyLocator, buildApiUrl } from './client'

export interface CompanyInstanceSummary {
    company_id: string
    company_name: string
    company_root: string | null
    mode: string
    lifecycle_state: string
    selected_family: string | null
}

export interface OperatorWorkflow {
    department: string
    department_name: string
    skill_id: string
    phase: string
    summary: string
    default_agents: string[]
    handoff_chain: string[]
    escalation_path: string[]
    acceptance_checks: string[]
    output: string[]
}

export interface OperatorAgentStatus {
    agent_id: string
    state: string
    last_run_id: string | null
    last_seen_at_utc: string | null
}

export interface OperatorStatus {
    operator: {
        agent_id: string
        display_name: string
        capabilities: string[]
    }
    company: {
        company_id: string
        name: string
        mode: string
        company_root: string | null
        family: string | null
    }
    workflows: OperatorWorkflow[]
    recent_runs: Array<{
        run_id: string
        skill_id: string
        department: string
        phase: string
        completion_state: string
        review_status: string
        updated_at_utc: string
        token_usage: number
    }>
    agents: OperatorAgentStatus[]
    budget: {
        blocking_count: number
        resources: Array<{
            resource_type: string
            state: string
            current_usage: number
            limit: number
        }>
    }
    memory: {
        recent_count: number
        recent: Array<{
            memory_id: string
            created_at_utc: string
            memory_type: string
            intent: string | null
            reply: string | null
        }>
    }
    companies: CompanyInstanceSummary[]
}

export interface OperatorChatResponse {
    operator: OperatorStatus['operator']
    company: OperatorStatus['company']
    reply: string
    intent: string
    intake: {
        normalized_objective: string
        scope_policy: string
        default_assumptions: string[]
        stage_boundary: {
            current_stage: string
            definition_of_done: string[]
        }
        clarifying_questions: string[]
    }
    selected_workflow: OperatorWorkflow | null
    dispatch_request: Record<string, unknown> | null
    dispatch_response: {
        run_id?: string
        status?: string
        events_url?: string
        snapshot_url?: string
        [key: string]: unknown
    } | null
    brain?: {
        confidence?: number
        fallback_reason?: string | null
        provider?: string | null
        model?: string | null
        routing_rationale?: string | null
        assumptions?: string[]
        actions?: Array<Record<string, unknown>>
    }
    action_results?: Array<Record<string, unknown>>
    status: OperatorStatus
}

export interface DispatchPreparedResponse {
    run_id?: string
    status?: string
    events_url?: string
    snapshot_url?: string
    [key: string]: unknown
}

export function companyKey(company: CompanyInstanceSummary) {
    return company.company_root || company.company_id || 'repo-global'
}

export function isCompanyInstance(company: CompanyInstanceSummary) {
    return Boolean(company.company_root) && company.mode !== 'repo-global' && company.company_id !== 'repo-global'
}

export function uniqueCompanies(rows: CompanyInstanceSummary[]) {
    return rows.filter((row, index, all) => all.findIndex((item) => companyKey(item) === companyKey(row)) === index)
}

export async function fetchCompanies(options: { instancesOnly?: boolean } = {}): Promise<CompanyInstanceSummary[]> {
    const payload = await apiJson<{ entries?: CompanyInstanceSummary[] }>('/companies', {
        query: options.instancesOnly ? { instances_only: true } : undefined,
        errorPrefix: 'companies request failed',
    })
    const rows = Array.isArray(payload.entries) ? payload.entries : []
    return options.instancesOnly ? rows.filter(isCompanyInstance) : rows
}

export async function fetchOperatorStatus(companyRoot?: string | null, companyId?: string | null): Promise<OperatorStatus> {
    const url = buildApiUrl('/operator')
    appendCompanyLocator(url, { companyRoot, companyId })
    return apiJsonUrl<OperatorStatus>(url, {
        errorPrefix: 'operator status failed',
    })
}

export async function sendOperatorMessage(payload: {
    message: string
    companyRoot?: string | null
    companyId?: string | null
    autoDispatch?: boolean
}): Promise<OperatorChatResponse> {
    return apiJson<OperatorChatResponse>('/operator/chat', {
        method: 'POST',
        body: bodyWithCompanyLocator(
            {
                message: payload.message,
                auto_dispatch: Boolean(payload.autoDispatch),
                use_llm: true,
                execute: true,
                async: true,
            },
            { companyRoot: payload.companyRoot, companyId: payload.companyId },
        ),
        errorPrefix: 'operator chat failed',
    })
}

export async function dispatchPreparedWorkflow(dispatchRequest: Record<string, unknown>): Promise<DispatchPreparedResponse> {
    return apiJson<DispatchPreparedResponse>('/dispatch', {
        method: 'POST',
        body: {
            ...dispatchRequest,
            execute: true,
            async: true,
        },
        errorPrefix: 'dispatch failed',
    })
}
