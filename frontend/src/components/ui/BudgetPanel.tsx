import { FormEvent, useEffect, useMemo, useState } from 'react'
import { fetchBudget, resetBudget, updateBudget } from '../../api/budget'
import type { BudgetEntry } from '../../api/budget'
import {
    companyKey,
    fetchCompanies,
    isCompanyInstance,
} from '../../api/operator'
import type { CompanyInstanceSummary } from '../../api/operator'
import type { OpentowerOverview } from '../../hooks/useOpentowerSnapshot'

interface BudgetPanelProps {
    snapshot: OpentowerOverview | null
    language: 'zh' | 'en'
    onClose: () => void
    onDataChanged?: () => void | Promise<void>
}

function defaultCompany(snapshot: OpentowerOverview | null): CompanyInstanceSummary {
    return {
        company_id: snapshot?.company_id || 'repo-global',
        company_name: snapshot?.company.name || 'OpenTower',
        company_root: snapshot?.company_root || null,
        mode: snapshot?.mode || 'repo-global',
        lifecycle_state: 'active',
        selected_family: snapshot?.company.family || null,
    }
}

function selectableCompanies(companies: CompanyInstanceSummary[], fallbackCompany: CompanyInstanceSummary) {
    const rows = [fallbackCompany, ...companies]
        .filter(isCompanyInstance)
        .filter((row, index, all) => all.findIndex((item) => companyKey(item) === companyKey(row)) === index)
    return rows.length ? rows : [fallbackCompany]
}

function companyBudgetRows(entries: BudgetEntry[]) {
    return entries
        .filter((row) => row.scope === 'company')
        .sort((left, right) => left.resource_type.localeCompare(right.resource_type))
}

function formatNumber(value: number | null | undefined) {
    if (typeof value !== 'number' || Number.isNaN(value)) {
        return '-'
    }
    return new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 }).format(value)
}

function budgetRatio(row: BudgetEntry | null) {
    if (!row || !row.limit) {
        return 0
    }
    return Math.max(0, Math.min((row.current_usage / row.limit) * 100, 999))
}

export default function BudgetPanel({ snapshot, language, onClose, onDataChanged }: BudgetPanelProps) {
    const fallbackCompany = useMemo(() => defaultCompany(snapshot), [snapshot])
    const [companies, setCompanies] = useState<CompanyInstanceSummary[]>([])
    const [selectedCompany, setSelectedCompany] = useState<CompanyInstanceSummary>(fallbackCompany)
    const [entries, setEntries] = useState<BudgetEntry[]>([])
    const [defaults, setDefaults] = useState<Record<string, number>>({})
    const [selectedResource, setSelectedResource] = useState('tokens')
    const [limitDraft, setLimitDraft] = useState('')
    const [reason, setReason] = useState('')
    const [loading, setLoading] = useState(false)
    const [error, setError] = useState<string | null>(null)
    const [notice, setNotice] = useState<string | null>(null)
    const [refreshNonce, setRefreshNonce] = useState(0)

    const rows = useMemo(() => companyBudgetRows(entries), [entries])
    const selected = rows.find((row) => row.resource_type === selectedResource) ?? rows[0] ?? null
    const ratio = budgetRatio(selected)
    const companyOptions = selectableCompanies(companies, fallbackCompany)

    useEffect(() => {
        setSelectedCompany((current) => {
            if (isCompanyInstance(current)) {
                return current
            }
            return isCompanyInstance(fallbackCompany) ? fallbackCompany : current
        })
    }, [fallbackCompany])

    useEffect(() => {
        let cancelled = false
        async function loadCompanies() {
            try {
                const rows = await fetchCompanies({ instancesOnly: true })
                if (!cancelled) {
                    setCompanies(rows.length ? rows : [fallbackCompany])
                    setSelectedCompany((current) => {
                        if (isCompanyInstance(current)) {
                            return current
                        }
                        return rows.find((row) => companyKey(row) === companyKey(fallbackCompany)) ?? rows[0] ?? fallbackCompany
                    })
                }
            } catch (err) {
                if (!cancelled) {
                    setError(err instanceof Error ? err.message : 'companies load failed')
                    setCompanies([fallbackCompany])
                }
            }
        }
        void loadCompanies()
        return () => {
            cancelled = true
        }
    }, [fallbackCompany])

    useEffect(() => {
        let cancelled = false
        async function loadBudget() {
            setLoading(true)
            setError(null)
            try {
                const payload = await fetchBudget({
                    companyRoot: selectedCompany.company_root,
                    companyId: selectedCompany.company_id,
                })
                if (!cancelled) {
                    const nextRows = payload.company_entries?.length ? payload.company_entries : companyBudgetRows(payload.entries || [])
                    setEntries(nextRows)
                    setDefaults(payload.defaults || {})
                    const nextSelected = nextRows.find((row) => row.resource_type === selectedResource) ?? nextRows[0]
                    if (nextSelected) {
                        setSelectedResource(nextSelected.resource_type)
                        setLimitDraft(String(nextSelected.limit || ''))
                    }
                }
            } catch (err) {
                if (!cancelled) {
                    setError(err instanceof Error ? err.message : 'budget load failed')
                    setEntries([])
                }
            } finally {
                if (!cancelled) {
                    setLoading(false)
                }
            }
        }
        void loadBudget()
        return () => {
            cancelled = true
        }
    }, [refreshNonce, selectedCompany.company_id, selectedCompany.company_root])

    useEffect(() => {
        if (selected) {
            setLimitDraft(String(selected.limit || ''))
        }
    }, [selected?.budget_id])

    async function applyLimit(event?: FormEvent) {
        event?.preventDefault()
        if (!selected || loading) {
            return
        }
        const parsed = Number(limitDraft)
        if (!Number.isFinite(parsed) || parsed <= 0) {
            setError(language === 'zh' ? '上限必须是大于 0 的数字。' : 'Limit must be a number greater than 0.')
            return
        }
        await mutateBudget(() => updateBudget({
            companyRoot: selectedCompany.company_root,
            companyId: selectedCompany.company_id,
            resourceType: selected.resource_type,
            limit: parsed,
            reason: reason || 'Budget limit updated from frontend.',
        }), language === 'zh' ? '预算上限已更新。' : 'Budget limit updated.')
    }

    async function resetUsage(resetLimit: boolean) {
        if (!selected || loading) {
            return
        }
        await mutateBudget(() => resetBudget({
            companyRoot: selectedCompany.company_root,
            companyId: selectedCompany.company_id,
            resourceType: selected.resource_type,
            resetLimit,
            reason: resetLimit ? 'Budget reset to default limit from frontend.' : 'Budget usage reset from frontend.',
        }), resetLimit
            ? (language === 'zh' ? '已清零用量并恢复默认上限。' : 'Usage reset and default limit restored.')
            : (language === 'zh' ? '已清零当前用量。' : 'Current usage reset.'))
    }

    async function mutateBudget(request: () => Promise<{ entries: BudgetEntry[]; company_entries?: BudgetEntry[]; defaults?: Record<string, number> }>, successText: string) {
        setLoading(true)
        setError(null)
        setNotice(null)
        try {
            const payload = await request()
            const nextRows = payload.company_entries?.length ? payload.company_entries : companyBudgetRows(payload.entries || [])
            setEntries(nextRows)
            setDefaults((current) => payload.defaults || current)
            const nextSelected = nextRows.find((row) => row.resource_type === selectedResource) ?? nextRows[0]
            if (nextSelected) {
                setSelectedResource(nextSelected.resource_type)
                setLimitDraft(String(nextSelected.limit || ''))
            }
            setRefreshNonce((value) => value + 1)
            void onDataChanged?.()
            setNotice(successText)
        } catch (err) {
            setError(err instanceof Error ? err.message : 'budget mutation failed')
        } finally {
            setLoading(false)
        }
    }

    return (
        <div className="budget-panel">
            <div className="drawer-header">
                <div className="drawer-title-wrap">
                    <span className="drawer-kicker">{language === 'zh' ? '预算控制' : 'Budget Control'}</span>
                    <strong className="drawer-title">{language === 'zh' ? '设置 / 重置' : 'Set / Reset'}</strong>
                    <span className="drawer-subtitle">{selectedCompany.company_name}</span>
                </div>
                <button type="button" className="drawer-close" onClick={onClose}>
                    {language === 'zh' ? '隐藏' : 'Hide'}
                </button>
            </div>

            <div className="budget-hero">
                <div>
                    <span>{language === 'zh' ? '当前资源' : 'Current Resource'}</span>
                    <strong>{selected?.resource_type ?? '-'}</strong>
                </div>
                <div className={`budget-state ${selected?.state || 'healthy'}`}>{selected?.state ?? 'sync'}</div>
            </div>

            <label className="operator-field">
                <span>{language === 'zh' ? '切换公司' : 'Company'}</span>
                <select
                    value={selectedCompany.company_root || selectedCompany.company_id}
                    onChange={(event) => {
                        const next = companyOptions.find((row) => companyKey(row) === event.target.value)
                        if (next) {
                            setSelectedCompany(next)
                        }
                    }}
                >
                    {[selectedCompany, ...companyOptions]
                        .filter((row, index, all) => all.findIndex((item) => companyKey(item) === companyKey(row)) === index)
                        .map((company) => (
                            <option key={companyKey(company)} value={companyKey(company)}>
                                {company.company_name}
                            </option>
                        ))}
                </select>
            </label>

            <label className="operator-field">
                <span>{language === 'zh' ? '预算项' : 'Resource'}</span>
                <select
                    value={selected?.resource_type || selectedResource}
                    onChange={(event) => setSelectedResource(event.target.value)}
                    disabled={loading || rows.length === 0}
                >
                    {rows.map((row) => (
                        <option value={row.resource_type} key={row.budget_id}>
                            {row.resource_type}
                        </option>
                    ))}
                </select>
            </label>

            <div className="budget-meter">
                <div className="budget-meter-head">
                    <span>{language === 'zh' ? '已用' : 'Used'}</span>
                    <strong>{Math.round(ratio)}%</strong>
                </div>
                <div className="budget-meter-track">
                    <span style={{ width: `${Math.min(ratio, 100)}%` }} />
                </div>
                <div className="budget-meter-foot">
                    <span>{formatNumber(selected?.current_usage)} / {formatNumber(selected?.limit)}</span>
                    <span>{language === 'zh' ? '默认' : 'Default'} {formatNumber(defaults[selected?.resource_type || ''])}</span>
                </div>
            </div>

            <form className="budget-form" onSubmit={applyLimit}>
                <label className="operator-field">
                    <span>{language === 'zh' ? '新上限' : 'New Limit'}</span>
                    <input
                        value={limitDraft}
                        onChange={(event) => setLimitDraft(event.target.value)}
                        inputMode="decimal"
                        placeholder={language === 'zh' ? '例如 220000' : 'e.g. 220000'}
                    />
                </label>
                <label className="operator-field">
                    <span>{language === 'zh' ? '原因' : 'Reason'}</span>
                    <input
                        value={reason}
                        onChange={(event) => setReason(event.target.value)}
                        placeholder={language === 'zh' ? '可选：为什么调整预算' : 'Optional: why this changes'}
                    />
                </label>
                <div className="budget-actions">
                    <button type="submit" disabled={loading || !selected}>
                        {language === 'zh' ? '应用上限' : 'Apply Limit'}
                    </button>
                    <button type="button" disabled={loading || !selected} onClick={() => void resetUsage(false)}>
                        {language === 'zh' ? '清零用量' : 'Reset Usage'}
                    </button>
                    <button type="button" disabled={loading || !selected} onClick={() => void resetUsage(true)}>
                        {language === 'zh' ? '恢复默认' : 'Default Reset'}
                    </button>
                </div>
            </form>

            <div className="budget-list">
                {rows.map((row) => (
                    <button
                        type="button"
                        className={`budget-row ${row.resource_type === selected?.resource_type ? 'active' : ''} ${row.state}`}
                        key={row.budget_id}
                        onClick={() => setSelectedResource(row.resource_type)}
                    >
                        <span>{row.resource_type}</span>
                        <strong>{formatNumber(row.current_usage)} / {formatNumber(row.limit)}</strong>
                        <em>{row.state}</em>
                    </button>
                ))}
                {!rows.length && <div className="operator-empty compact">{language === 'zh' ? '暂无预算记录。' : 'No budget records.'}</div>}
            </div>

            {notice && <div className="output-notice">{notice}</div>}
            {error && <div className="operator-error">{error}</div>}
        </div>
    )
}
