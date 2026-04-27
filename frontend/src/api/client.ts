const DEFAULT_API_BASE = '/api'

export interface CompanyLocator {
    companyRoot?: string | null
    companyId?: string | null
    useDefaultCompanyRoot?: boolean
}

export interface ApiJsonOptions {
    method?: 'GET' | 'POST'
    query?: Record<string, string | number | boolean | null | undefined>
    body?: unknown
    signal?: AbortSignal
    errorPrefix?: string
}

export function resolveApiBase() {
    const value = (import.meta.env.VITE_OPENTOWER_API_BASE || DEFAULT_API_BASE).trim()
    return value.endsWith('/') ? value.slice(0, -1) : value
}

export function defaultCompanyRoot() {
    return (import.meta.env.VITE_OPENTOWER_COMPANY_ROOT || '').trim()
}

export function buildApiUrl(path: string, query?: Record<string, string | number | boolean | null | undefined>) {
    const normalizedPath = path.startsWith('/') ? path : `/${path}`
    const url = new URL(`${resolveApiBase()}${normalizedPath}`, window.location.origin)
    Object.entries(query || {}).forEach(([key, value]) => {
        if (value === null || value === undefined || value === '') {
            return
        }
        url.searchParams.set(key, String(value))
    })
    return url
}

export function appendCompanyLocator(url: URL, locator: CompanyLocator = {}) {
    const companyRoot = (locator.companyRoot || (locator.useDefaultCompanyRoot ? defaultCompanyRoot() : '')).trim()
    if (companyRoot) {
        url.searchParams.set('company_root', companyRoot)
        return
    }
    const companyId = (locator.companyId || '').trim()
    if (companyId && companyId !== 'repo-global') {
        url.searchParams.set('company_id', companyId)
    }
}

export function bodyWithCompanyLocator<T extends Record<string, unknown>>(body: T, locator: CompanyLocator = {}) {
    const companyRoot = (locator.companyRoot || '').trim()
    const companyId = (locator.companyId || '').trim()
    return {
        ...body,
        company_root: companyRoot || undefined,
        company_id: companyRoot || companyId === 'repo-global' ? undefined : companyId || undefined,
    }
}

export async function apiJson<T>(path: string, options: ApiJsonOptions = {}): Promise<T> {
    const url = buildApiUrl(path, options.query).toString()
    return apiJsonUrl<T>(url, options)
}

export async function apiJsonUrl<T>(url: URL | string, options: ApiJsonOptions = {}): Promise<T> {
    const method = options.method || 'GET'
    const targetUrl = typeof url === 'string' ? url : url.toString()
    const response = await fetch(targetUrl, {
        method,
        headers: {
            Accept: 'application/json',
            ...(options.body === undefined ? {} : { 'Content-Type': 'application/json' }),
        },
        body: options.body === undefined ? undefined : JSON.stringify(options.body),
        signal: options.signal,
    })
    if (!response.ok) {
        const text = await response.text()
        const prefix = options.errorPrefix || `${method} ${targetUrl} failed`
        throw new Error(`${prefix}: ${response.status} ${text.slice(0, 240)}`)
    }
    return (await response.json()) as T
}
