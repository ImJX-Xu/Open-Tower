import { apiJson, apiJsonUrl, appendCompanyLocator, buildApiUrl } from './client'

export type LiveRunEventName =
    | 'dispatch_completed'
    | 'run_started'
    | 'turn_started'
    | 'tool_action_started'
    | 'tool_action_completed'
    | 'tool_action_failed'
    | 'turn_completed'
    | 'run_completed'
    | 'run_failed'
    | 'heartbeat'

export interface LiveRunEvent {
    event_id: string
    sequence: number
    run_id: string
    event: LiveRunEventName | string
    timestamp_utc: string
    status?: string
    department?: string
    skill_id?: string
    phase?: string
    stage_id?: string
    loop_id?: string
    provider?: string
    turn_index?: number
    turn_count?: number
    agent_id?: string
    display_name?: string
    model?: string
    code_tool_profile?: string
    allowed_code_tools?: string[]
    stop_reason?: string
    usage?: Record<string, unknown>
    token_delta?: number | null
    output_preview?: string
    tool_iteration?: number
    action_index?: number
    tool_name?: string
    tool_action?: Record<string, unknown>
    tool_status?: string
    tool_summary?: string
    path?: string
    command?: string[] | string
    changed_files?: string[]
    returncode?: number
    duration_ms?: number
    transcript_file?: string
    final_output_file?: string
    group_chat_file?: string
    error?: string
}

export interface LiveRunTotals {
    tokens: number
    token_usage_known: boolean
    turns: number
    agents: number
}

export interface LiveRunSnapshot {
    run_id: string
    status: string
    events: LiveRunEvent[]
    totals: LiveRunTotals
}

export interface StartLiveRunPayload {
    department: string
    skill_id: string
    objective: string
    company_root?: string | null
    max_tokens?: number
    temperature?: number
}

export interface StartLiveRunResponse {
    run_id: string
    status: string
    events_url: string
    snapshot_url: string
    job?: {
        job_id: string
        run_id: string
        status: string
        created_at_utc: string
        updated_at_utc: string
        error?: string
    }
}

export function buildRunEventsUrl(runId: string, companyRoot?: string | null) {
    const url = buildApiUrl(`/runs/${encodeURIComponent(runId)}/events`)
    appendCompanyLocator(url, { companyRoot, useDefaultCompanyRoot: true })
    return url.toString()
}

export function buildRunEventSnapshotUrl(runId: string, companyRoot?: string | null) {
    const url = buildApiUrl(`/runs/${encodeURIComponent(runId)}/events/snapshot`)
    appendCompanyLocator(url, { companyRoot, useDefaultCompanyRoot: true })
    return url.toString()
}

export async function startLiveRun(payload: StartLiveRunPayload): Promise<StartLiveRunResponse> {
    return apiJson<StartLiveRunResponse>('/dispatch', {
        method: 'POST',
        body: {
            ...payload,
            execute: true,
            async: true,
        },
        errorPrefix: 'live dispatch failed',
    })
}

export async function fetchRunEventSnapshot(runId: string, companyRoot?: string | null): Promise<LiveRunSnapshot> {
    return apiJsonUrl<LiveRunSnapshot>(buildRunEventSnapshotUrl(runId, companyRoot), {
        errorPrefix: 'run event snapshot failed',
    })
}

export function openRunEventStream(runId: string, companyRoot?: string | null) {
    return new EventSource(buildRunEventsUrl(runId, companyRoot))
}
