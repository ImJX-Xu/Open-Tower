import { apiJson, apiJsonUrl, appendCompanyLocator, bodyWithCompanyLocator, buildApiUrl } from './client'

export interface BudgetEntry {
    budget_id: string
    scope: string
    scope_id: string
    resource_type: string
    limit: number
    current_usage: number
    state: string
    policy_tier: string
    owner_role: string
    reset_window?: string
    updated_at_utc?: string
}

export interface BudgetPayload {
    mode?: string
    company_root?: string | null
    company_id?: string
    entries: BudgetEntry[]
    company_entries?: BudgetEntry[]
    defaults?: Record<string, number>
    updated?: BudgetEntry | null
}

export async function fetchBudget(payload: {
    companyRoot?: string | null
    companyId?: string | null
}): Promise<BudgetPayload> {
    const url = buildApiUrl('/budget')
    appendCompanyLocator(url, { companyRoot: payload.companyRoot, companyId: payload.companyId })
    return apiJsonUrl<BudgetPayload>(url, {
        errorPrefix: 'budget request failed',
    })
}

export async function updateBudget(payload: {
    companyRoot?: string | null
    companyId?: string | null
    resourceType: string
    limit?: number
    resetUsage?: boolean
    reason?: string
}): Promise<BudgetPayload> {
    return apiJson<BudgetPayload>('/budget/update', {
        method: 'POST',
        body: bodyWithCompanyLocator(
            {
                resource_type: payload.resourceType,
                limit: payload.limit,
                reset_usage: payload.resetUsage,
                reason: payload.reason,
            },
            { companyRoot: payload.companyRoot, companyId: payload.companyId },
        ),
        errorPrefix: 'budget update failed',
    })
}

export async function resetBudget(payload: {
    companyRoot?: string | null
    companyId?: string | null
    resourceType: string
    resetLimit?: boolean
    reason?: string
}): Promise<BudgetPayload> {
    return apiJson<BudgetPayload>('/budget/reset', {
        method: 'POST',
        body: bodyWithCompanyLocator(
            {
                resource_type: payload.resourceType,
                reset_limit: payload.resetLimit,
                reason: payload.reason,
            },
            { companyRoot: payload.companyRoot, companyId: payload.companyId },
        ),
        errorPrefix: 'budget reset failed',
    })
}
