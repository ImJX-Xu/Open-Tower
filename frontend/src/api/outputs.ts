import { apiJson, apiJsonUrl, appendCompanyLocator, bodyWithCompanyLocator, buildApiUrl } from './client'

export interface OutputFileEntry {
    name: string
    path: string
    relative_path: string
    kind: 'final_output' | 'tool_evidence' | 'artifact' | string
    run_id: string | null
    size_bytes: number
    modified_at_utc: string
}

export interface OutputsPayload {
    mode: string
    company_root: string | null
    output_dir: string
    entries: OutputFileEntry[]
    total_count: number
}

export interface OutputCompanySummary {
    company_id: string
    company_name: string
    company_root: string | null
    mode: string
    output_dir: string | null
    total_count: number
    latest_output_modified_at_utc: string | null
    latest_output_name: string | null
    error: string | null
}

export interface OutputsSummaryPayload {
    entries: OutputCompanySummary[]
    company_count: number
    total_count: number
    generated_at_utc: string
}

export interface OpenOutputsFolderPayload {
    opened: boolean
    output_dir: string
    total_count: number
}

export function outputCompanyKey(row: { company_root?: string | null; company_id?: string | null }) {
    return row.company_root || row.company_id || 'repo-global'
}

export async function fetchOutputs(payload: {
    companyRoot?: string | null
    companyId?: string | null
    limit?: number
}): Promise<OutputsPayload> {
    const url = buildApiUrl('/outputs')
    appendCompanyLocator(url, { companyRoot: payload.companyRoot, companyId: payload.companyId })
    if (payload.limit) {
        url.searchParams.set('limit', String(payload.limit))
    }
    return apiJsonUrl<OutputsPayload>(url, {
        errorPrefix: 'outputs request failed',
    })
}

export async function fetchOutputsSummary(): Promise<OutputsSummaryPayload> {
    return apiJson<OutputsSummaryPayload>('/outputs/summary', {
        errorPrefix: 'outputs summary request failed',
    })
}

export async function openOutputsFolder(payload: {
    companyRoot?: string | null
    companyId?: string | null
}): Promise<OpenOutputsFolderPayload> {
    return apiJson<OpenOutputsFolderPayload>('/outputs/open-folder', {
        method: 'POST',
        body: bodyWithCompanyLocator({}, { companyRoot: payload.companyRoot, companyId: payload.companyId }),
        errorPrefix: 'open outputs folder failed',
    })
}
