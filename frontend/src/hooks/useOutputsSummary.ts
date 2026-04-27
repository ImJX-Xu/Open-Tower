import { useCallback, useEffect, useMemo, useState } from 'react'
import { fetchOutputsSummary, outputCompanyKey } from '../api/outputs'
import type { OutputsSummaryPayload } from '../api/outputs'

const OUTPUT_READ_MARKS_KEY = 'opentower.outputs.readMarks.v1'
const DEFAULT_OUTPUTS_POLL_MS = 12000

type ReadMarks = Record<string, string>

function readStoredMarks(): ReadMarks {
    try {
        const raw = window.localStorage.getItem(OUTPUT_READ_MARKS_KEY)
        if (!raw) {
            return {}
        }
        const parsed = JSON.parse(raw) as unknown
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
            return {}
        }
        const marks: ReadMarks = {}
        for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
            if (typeof value === 'string') {
                marks[key] = value
            }
        }
        return marks
    } catch {
        return {}
    }
}

function writeStoredMarks(marks: ReadMarks) {
    try {
        window.localStorage.setItem(OUTPUT_READ_MARKS_KEY, JSON.stringify(marks))
    } catch {
        // localStorage can be unavailable in privacy mode; unread badges still work in memory.
    }
}

function parseTime(value: string | null | undefined) {
    if (!value) {
        return 0
    }
    const parsed = Date.parse(value)
    return Number.isFinite(parsed) ? parsed : 0
}

function isUnread(latestOutputAt: string | null, mark: string | undefined, totalCount: number) {
    if (totalCount <= 0 || !latestOutputAt) {
        return false
    }
    if (!mark) {
        return true
    }
    return parseTime(latestOutputAt) > parseTime(mark)
}

export function useOutputsSummary() {
    const [summary, setSummary] = useState<OutputsSummaryPayload | null>(null)
    const [readMarks, setReadMarks] = useState<ReadMarks>(() => readStoredMarks())
    const [error, setError] = useState<string | null>(null)

    const refresh = useCallback(async () => {
        try {
            const payload = await fetchOutputsSummary()
            setSummary(payload)
            setError(null)
        } catch (err) {
            setError(err instanceof Error ? err.message : 'outputs summary request failed')
        }
    }, [])

    useEffect(() => {
        void refresh()
        const pollMs = Math.max(Number(import.meta.env.VITE_OPENTOWER_OUTPUTS_POLL_MS || DEFAULT_OUTPUTS_POLL_MS), 3000)
        const timer = window.setInterval(() => {
            void refresh()
        }, pollMs)
        return () => window.clearInterval(timer)
    }, [refresh])

    const unreadCompanyKeys = useMemo(() => {
        const keys = new Set<string>()
        for (const row of summary?.entries ?? []) {
            const key = outputCompanyKey(row)
            if (isUnread(row.latest_output_modified_at_utc, readMarks[key], row.total_count)) {
                keys.add(key)
            }
        }
        return keys
    }, [readMarks, summary?.entries])

    const markCompanyRead = useCallback((companyKey: string, latestOutputAt?: string | null) => {
        const matched = summary?.entries.find((row) => outputCompanyKey(row) === companyKey)
        const mark = latestOutputAt || matched?.latest_output_modified_at_utc || new Date().toISOString()
        setReadMarks((current) => {
            const next = { ...current, [companyKey]: mark }
            writeStoredMarks(next)
            return next
        })
    }, [summary?.entries])

    const totalOutputCount = summary?.total_count ?? 0
    const unreadCount = unreadCompanyKeys.size

    return {
        summary,
        error,
        unreadCompanyKeys,
        anyUnread: unreadCount > 0,
        unreadCount,
        totalOutputCount,
        refresh,
        markCompanyRead,
    }
}
