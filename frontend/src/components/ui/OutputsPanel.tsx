import { useEffect, useMemo, useState } from 'react'
import { fetchCompanies } from '../../api/operator'
import type { CompanyInstanceSummary } from '../../api/operator'
import { fetchOutputs, openOutputsFolder, outputCompanyKey } from '../../api/outputs'
import type { OutputCompanySummary, OutputFileEntry, OutputsPayload, OutputsSummaryPayload } from '../../api/outputs'
import type { OpentowerOverview } from '../../hooks/useOpentowerSnapshot'
import type { UiLanguage } from '../../utils/uiCopy'

interface OutputsPanelProps {
    snapshot: OpentowerOverview | null
    language: UiLanguage
    onClose: () => void
    onOpenRun?: (runId: string) => void
    outputSummary?: OutputsSummaryPayload | null
    unreadCompanyKeys?: ReadonlySet<string>
    onCompanyRead?: (companyKey: string, latestOutputAt?: string | null) => void
    onOutputsChanged?: () => void | Promise<void>
}

function fallbackCompany(snapshot: OpentowerOverview | null): CompanyInstanceSummary {
    return {
        company_id: snapshot?.company_id || 'repo-global',
        company_name: snapshot?.company.name || 'OpenTower',
        company_root: snapshot?.company_root || null,
        mode: snapshot?.mode || 'repo-global',
        lifecycle_state: 'active',
        selected_family: snapshot?.company.family || null,
    }
}

function companyKey(company: CompanyInstanceSummary) {
    return company.company_root || company.company_id || 'repo-global'
}

function isCompanyInstance(company: CompanyInstanceSummary) {
    return Boolean(company.company_root) && company.mode !== 'repo-global' && company.company_id !== 'repo-global'
}

function selectableCompanies(companies: CompanyInstanceSummary[], fallbackCompany: CompanyInstanceSummary) {
    const rows = [fallbackCompany, ...companies]
        .filter(isCompanyInstance)
        .filter((row, index, all) => all.findIndex((item) => companyKey(item) === companyKey(row)) === index)
    return rows.length ? rows : [fallbackCompany]
}

function summaryToCompany(row: OutputCompanySummary): CompanyInstanceSummary {
    return {
        company_id: row.company_id,
        company_name: row.company_name,
        company_root: row.company_root,
        mode: row.mode,
        lifecycle_state: 'active',
        selected_family: null,
    }
}

function shortPath(path: string | null | undefined) {
    if (!path) {
        return '—'
    }
    const parts = path.replace(/\\/g, '/').split('/').filter(Boolean)
    return parts.slice(-4).join('/')
}

function formatSize(bytes: number) {
    if (!Number.isFinite(bytes) || bytes <= 0) {
        return '0 B'
    }
    if (bytes >= 1024 * 1024) {
        return `${(bytes / 1024 / 1024).toFixed(1)} MB`
    }
    if (bytes >= 1024) {
        return `${(bytes / 1024).toFixed(1)} KB`
    }
    return `${bytes} B`
}

function formatTime(value: string) {
    const date = new Date(value)
    if (Number.isNaN(date.getTime())) {
        return '--:--'
    }
    return date.toLocaleString([], {
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
    })
}

function kindLabel(kind: string, language: UiLanguage) {
    const labels: Record<string, { zh: string; en: string }> = {
        final_output: { zh: '最终产出', en: 'Final' },
        tool_evidence: { zh: '工具证据', en: 'Tool' },
        artifact: { zh: '产物', en: 'Artifact' },
    }
    return labels[kind]?.[language] ?? kind
}

function compactRunId(runId: string | null) {
    if (!runId) {
        return '—'
    }
    return runId.replace(/^run-/, '').slice(-14).toUpperCase()
}

export default function OutputsPanel({
    snapshot,
    language,
    onClose,
    onOpenRun,
    outputSummary,
    unreadCompanyKeys,
    onCompanyRead,
    onOutputsChanged,
}: OutputsPanelProps) {
    const initialCompany = useMemo(() => fallbackCompany(snapshot), [snapshot])
    const [companies, setCompanies] = useState<CompanyInstanceSummary[]>([initialCompany])
    const [selectedCompany, setSelectedCompany] = useState<CompanyInstanceSummary>(initialCompany)
    const [outputs, setOutputs] = useState<OutputsPayload | null>(null)
    const [loading, setLoading] = useState(false)
    const [opening, setOpening] = useState(false)
    const [error, setError] = useState<string | null>(null)
    const [notice, setNotice] = useState<string | null>(null)
    const [refreshNonce, setRefreshNonce] = useState(0)
    const companyOptions = useMemo(() => selectableCompanies(companies, initialCompany), [companies, initialCompany])
    const selectedCompanyKey = companyKey(selectedCompany)

    useEffect(() => {
        setSelectedCompany((current) => {
            if (isCompanyInstance(current)) {
                return current
            }
            return isCompanyInstance(initialCompany) ? initialCompany : current
        })
        setCompanies((current) => {
            const merged = [initialCompany, ...current]
            return merged.filter(
                (row, index, all) => all.findIndex((item) => companyKey(item) === companyKey(row)) === index,
            )
        })
    }, [initialCompany])

    useEffect(() => {
        let cancelled = false
        fetchCompanies({ instancesOnly: true })
            .then((rows) => {
                if (cancelled) {
                    return
                }
                setCompanies((current) => {
                    const merged = [selectedCompany, initialCompany, ...rows, ...current]
                    return merged.filter(
                        (row, index, all) => all.findIndex((item) => companyKey(item) === companyKey(row)) === index,
                    )
                })
                setSelectedCompany((current) => {
                    if (isCompanyInstance(current)) {
                        return current
                    }
                    const fallbackMatch = rows.find((row) => companyKey(row) === companyKey(initialCompany))
                    return fallbackMatch ?? rows[0] ?? initialCompany
                })
            })
            .catch(() => undefined)
        return () => {
            cancelled = true
        }
    }, [initialCompany, selectedCompany])

    useEffect(() => {
        if (!outputSummary?.entries.length) {
            return
        }
        setCompanies((current) => {
            const merged = [...outputSummary.entries.map(summaryToCompany), ...current]
            return merged.filter(
                (row, index, all) => all.findIndex((item) => companyKey(item) === companyKey(row)) === index,
            )
        })
    }, [outputSummary?.entries])

    useEffect(() => {
        let cancelled = false
        setLoading(true)
        setError(null)
        fetchOutputs({
            companyRoot: selectedCompany.company_root,
            companyId: selectedCompany.company_id,
            limit: 120,
        })
            .then((payload) => {
                if (!cancelled) {
                    setOutputs(payload)
                    const latestOutputAt = payload.entries[0]?.modified_at_utc
                        ?? outputSummary?.entries.find((row) => outputCompanyKey(row) === selectedCompanyKey)?.latest_output_modified_at_utc
                    if (payload.total_count > 0) {
                        onCompanyRead?.(selectedCompanyKey, latestOutputAt)
                    }
                }
            })
            .catch((err: unknown) => {
                if (!cancelled) {
                    setError(err instanceof Error ? err.message : 'outputs request failed')
                    setOutputs(null)
                }
            })
            .finally(() => {
                if (!cancelled) {
                    setLoading(false)
                }
            })
        return () => {
            cancelled = true
        }
    }, [
        onCompanyRead,
        outputSummary?.entries,
        refreshNonce,
        selectedCompany.company_id,
        selectedCompany.company_root,
        selectedCompanyKey,
    ])

    const stats = useMemo(() => {
        const entries = outputs?.entries ?? []
        return {
            total: outputs?.total_count ?? 0,
            final: entries.filter((entry) => entry.kind === 'final_output').length,
            tools: entries.filter((entry) => entry.kind === 'tool_evidence').length,
        }
    }, [outputs])

    async function handleOpenFolder() {
        setOpening(true)
        setError(null)
        setNotice(null)
        try {
            const payload = await openOutputsFolder({
                companyRoot: selectedCompany.company_root,
                companyId: selectedCompany.company_id,
            })
            void onOutputsChanged?.()
            setNotice(
                language === 'zh'
                    ? `已打开产出文件夹：${shortPath(payload.output_dir)}`
                    : `Opened output folder: ${shortPath(payload.output_dir)}`,
            )
        } catch (err) {
            setError(err instanceof Error ? err.message : 'open outputs folder failed')
        } finally {
            setOpening(false)
        }
    }

    function renderEntry(entry: OutputFileEntry) {
        return (
            <div className={`output-row ${entry.kind}`} key={entry.path}>
                <div className="output-row-main">
                    <div className="output-row-title">
                        <span>{kindLabel(entry.kind, language)}</span>
                        <strong>{entry.name}</strong>
                    </div>
                    <div className="output-row-meta">
                        <span>{compactRunId(entry.run_id)}</span>
                        <span>{formatSize(entry.size_bytes)}</span>
                        <span>{formatTime(entry.modified_at_utc)}</span>
                    </div>
                    <code title={entry.path}>{shortPath(entry.path)}</code>
                </div>
                {entry.run_id && onOpenRun && (
                    <button
                        type="button"
                        onClick={(event) => {
                            event.preventDefault()
                            event.stopPropagation()
                            onOpenRun(entry.run_id as string)
                        }}
                        title={language === 'zh' ? '打开对应工作群' : 'Open related workgroup'}
                    >
                        {language === 'zh' ? '查看工作群' : 'Workgroup'}
                    </button>
                )}
            </div>
        )
    }

    return (
        <div className="overview-panel output-panel">
            <div className="drawer-header">
                <div className="drawer-title-wrap">
                    <span className="drawer-kicker">{language === 'zh' ? '产出中心' : 'Output Center'}</span>
                    <strong className="drawer-title">{language === 'zh' ? '产出' : 'Outputs'}</strong>
                    <span className="drawer-subtitle">{selectedCompany.company_name}</span>
                </div>
                <button type="button" className="drawer-close" onClick={onClose}>
                    {language === 'zh' ? '隐藏' : 'Hide'}
                </button>
            </div>

            <div className="operator-hero output-hero">
                <div>
                    <span className="operator-eyebrow">{language === 'zh' ? '当前产出目录' : 'Current Output Directory'}</span>
                    <strong title={outputs?.output_dir || ''}>{shortPath(outputs?.output_dir)}</strong>
                </div>
                <span className={`operator-pulse ${loading || opening ? 'busy' : 'ready'}`} />
            </div>

            <label className="operator-field">
                <span>{language === 'zh' ? '切换公司' : 'Company'}</span>
                <select
                    value={companyKey(selectedCompany)}
                    onChange={(event) => {
                        const next = companyOptions.find((row) => companyKey(row) === event.target.value)
                        if (next) {
                            setSelectedCompany(next)
                            setNotice(null)
                        }
                    }}
                >
                    {[selectedCompany, ...companyOptions]
                        .filter((row, index, all) => all.findIndex((item) => companyKey(item) === companyKey(row)) === index)
                        .map((company) => (
                            <option key={companyKey(company)} value={companyKey(company)}>
                                {company.company_name}{unreadCompanyKeys?.has(companyKey(company)) ? ' •' : ''}
                            </option>
                        ))}
                </select>
            </label>

            <div className="operator-status-grid output-status-grid">
                <div>
                    <span>{language === 'zh' ? '全部文件' : 'Files'}</span>
                    <strong>{stats.total}</strong>
                </div>
                <div>
                    <span>{language === 'zh' ? '最终产出' : 'Final'}</span>
                    <strong>{stats.final}</strong>
                </div>
                <div>
                    <span>{language === 'zh' ? '工具证据' : 'Tools'}</span>
                    <strong>{stats.tools}</strong>
                </div>
            </div>

            <div className="output-actions">
                <button type="button" onClick={() => void handleOpenFolder()} disabled={opening}>
                    {opening ? (language === 'zh' ? '打开中…' : 'Opening…') : (language === 'zh' ? '打开产出文件夹' : 'Open Output Folder')}
                </button>
                <button
                    type="button"
                    onClick={() => {
                        setNotice(null)
                        setRefreshNonce((value) => value + 1)
                        void onOutputsChanged?.()
                    }}
                    disabled={loading}
                >
                    {language === 'zh' ? '刷新' : 'Refresh'}
                </button>
            </div>

            {notice && <div className="output-notice">{notice}</div>}
            {error && <div className="operator-error">{error}</div>}

            <div className="signal-section">
                <div className="signal-section-header">
                    <span>{language === 'zh' ? '最近产出' : 'Recent Outputs'}</span>
                    <span>{loading ? '…' : outputs?.entries.length ?? 0}</span>
                </div>
                <div className="output-list">
                    {outputs?.entries.length ? (
                        outputs.entries.map(renderEntry)
                    ) : (
                        <div className="empty-state">
                            {loading
                                ? (language === 'zh' ? '正在读取产出…' : 'Loading outputs…')
                                : (language === 'zh' ? '这个公司还没有产出文件。' : 'No output files for this company yet.')}
                        </div>
                    )}
                </div>
            </div>
        </div>
    )
}
