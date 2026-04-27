'use client'

import { useEffect, useMemo, useRef, useState } from 'react'
import { useUiLanguage } from '../../hooks/useUiLanguage'
import type { OpentowerOverview } from '../../hooks/useOpentowerSnapshot'
import { ElevatorState } from '../../hooks/useElevator'
import type { ControlPlaneViewModel } from '../../utils/controlPlane'
import {
    getUiCopy,
    localizeBuildingSubtitle,
    translateActivityLabel,
    translateAgeLabel,
    translateAgentToneLabel,
    translateConnectionStateLabel,
    translateDelimitedLabel,
    translateDepartmentStateLabel,
    translateModeLabel,
    translateStatusReason,
} from '../../utils/uiCopy'
import { buildingName, buildingSubtitle } from '../../utils/floorConfig'

interface HUDProps {
    elevator: ElevatorState
    snapshot: OpentowerOverview | null
    controlPlane: ControlPlaneViewModel
}

function useAnimatedCounter(target: number, speed: number = 0.18) {
    const [value, setValue] = useState(target)
    const rafRef = useRef<number>(0)

    useEffect(() => {
        let current = value

        const animate = () => {
            const delta = target - current
            if (Math.abs(delta) < 0.1) {
                setValue(target)
                return
            }
            current += delta * speed
            setValue(parseFloat(current.toFixed(1)))
            rafRef.current = requestAnimationFrame(animate)
        }

        rafRef.current = requestAnimationFrame(animate)
        return () => cancelAnimationFrame(rafRef.current)
    }, [target, speed, value])

    return value
}

function formatPath(path: string | null | undefined) {
    if (!path) {
        return 'repo-global'
    }
    const normalized = path.replace(/\\/g, '/')
    const parts = normalized.split('/').filter(Boolean)
    return parts.slice(-3).join('/')
}

export default function HUD({ elevator, snapshot, controlPlane }: HUDProps) {
    const { currentFloor, goToFloor, totalFloors } = elevator
    const navRef = useRef<HTMLDivElement>(null)
    const [hoveredFloor, setHoveredFloor] = useState<number | null>(null)
    const [sectorOpen, setSectorOpen] = useState(false)
    const [rightPanel, setRightPanel] = useState<'overview' | 'nav' | null>(null)
    const { language, toggleLanguage } = useUiLanguage()
    const copy = getUiCopy(language)

    const animatedAgents = useAnimatedCounter(controlPlane.currentFloor.agents)
    const animatedHotAgents = useAnimatedCounter(controlPlane.currentFloor.hotAgents)
    const animatedWorkflows = useAnimatedCounter(controlPlane.currentFloor.workflows)
    const animatedArtifacts = useAnimatedCounter(controlPlane.currentFloor.artifacts)
    const currentFloorLabel = currentFloor.toString().padStart(2, '0')
    const currentFloorTone = `state-${controlPlane.currentFloor.status}`
    const connectionLabel = translateConnectionStateLabel(controlPlane.connectionState, language)
    const currentFloorStatusLabel = translateDepartmentStateLabel(controlPlane.currentFloor.status, language)
    const overviewToggleCaption = `${connectionLabel} / ${controlPlane.blockedCount} ${copy.blockers}`
    const floorToggleCaption = `${controlPlane.currentFloor.sectorName} / ${controlPlane.hotDepartmentCount} ${copy.hot}`

    useEffect(() => {
        if (!navRef.current) {
            return
        }
        const container = navRef.current
        const activeBtn = container.querySelector('.floor-btn.active') as HTMLElement | null
        if (!activeBtn) {
            return
        }
        const containerRect = container.getBoundingClientRect()
        const btnRect = activeBtn.getBoundingClientRect()
        const offset = btnRect.top - containerRect.top - containerRect.height / 2 + btnRect.height / 2
        container.scrollTop += offset * 0.3
    }, [currentFloor])

    const visibleFloors = useMemo(() => {
        const floors: number[] = []
        for (let i = totalFloors; i >= 1; i -= 1) {
            if (
                i === totalFloors ||
                i === 1 ||
                i <= 20 ||
                i % 5 === 0 ||
                i === currentFloor ||
                Math.abs(i - currentFloor) <= 2
            ) {
                floors.push(i)
            }
        }
        return [...new Set(floors)].sort((a, b) => b - a)
    }, [totalFloors, currentFloor])

    const toggleRightPanel = (panel: 'overview' | 'nav') => {
        setRightPanel((current) => (current === panel ? null : panel))
    }

    return (
        <div className="hud" data-ui-language={language}>
            <div className="hud-topbar">
                <div className="title-overlay">{buildingName} // {language === 'zh' ? localizeBuildingSubtitle(language) : buildingSubtitle}</div>
                <button
                    type="button"
                    className="language-toggle"
                    onClick={toggleLanguage}
                    aria-label={copy.languageSwitch}
                    title={copy.languageSwitch}
                >
                    <span className={language === 'zh' ? 'active' : ''}>中</span>
                    <span className="language-toggle-separator">/</span>
                    <span className={language === 'en' ? 'active' : ''}>EN</span>
                </button>
            </div>

            <div className="hud-dock hud-dock-left">
                <button
                    type="button"
                    className={`hud-toggle hud-toggle-sector ${sectorOpen ? 'open' : ''} ${currentFloorTone}`}
                    onClick={() => setSectorOpen((open) => !open)}
                    aria-expanded={sectorOpen}
                >
                    <span className="hud-toggle-label">{copy.sector}</span>
                    <strong className="hud-toggle-value">{currentFloorLabel}</strong>
                    <span className="hud-toggle-caption">{controlPlane.currentFloor.sectorName}</span>
                </button>

                <aside className={`hud-drawer hud-drawer-left ${sectorOpen ? 'open' : 'closed'}`}>
                    <div className={`floor-info ${currentFloorTone}`}>
                        <div className="drawer-header">
                            <div className="drawer-title-wrap">
                                <span className="drawer-kicker">{copy.currentSector}</span>
                                <strong className="drawer-title">F{currentFloorLabel}</strong>
                                <span className="drawer-subtitle">{controlPlane.currentFloor.sectorName}</span>
                            </div>
                            <button type="button" className="drawer-close" onClick={() => setSectorOpen(false)}>
                                {copy.hide}
                            </button>
                        </div>

                        <div className="status-strip">
                            <span className={`status-pill ${controlPlane.connectionState}`}>{connectionLabel}</span>
                            <span className={`status-pill ${currentFloorTone}`}>{currentFloorStatusLabel}</span>
                            <span>{translateStatusReason(controlPlane.currentFloor.statusReason, language)}</span>
                        </div>

                        <div className="floor-summary">
                            <div className="floor-summary-line">
                                <span className="floor-summary-label">{copy.owner}</span>
                                <strong className="floor-summary-value">
                                    {controlPlane.currentFloor.owner ?? translateStatusReason('Ambient Layer', language)}
                                </strong>
                            </div>
                            <div className="floor-summary-line">
                                <span className="floor-summary-label">{copy.latestActivity}</span>
                                <strong className="floor-summary-value">
                                    {translateActivityLabel(controlPlane.currentFloor.latestActivityLabel, language)}
                                </strong>
                            </div>
                        </div>

                        <div className="metrics-panel">
                            <div className="metric">
                                <span className="metric-label">{copy.run}</span>
                                <span className="metric-value burn">{controlPlane.currentFloor.latestRunLabel}</span>
                            </div>
                            <div className="metric">
                                <span className="metric-label">{copy.review}</span>
                                <span className="metric-value zicr">
                                    {translateDelimitedLabel(controlPlane.currentFloor.latestReviewLabel, language)}
                                </span>
                            </div>
                            <div className="metric">
                                <span className="metric-label">{copy.agents}</span>
                                <span className="metric-value roi">{Math.round(animatedAgents)}</span>
                            </div>
                            <div className="metric">
                                <span className="metric-label">{copy.hot}</span>
                                <span className="metric-value nodes">{Math.round(animatedHotAgents)}</span>
                            </div>
                            <div className="metric">
                                <span className="metric-label">{copy.workflows}</span>
                                <span className="metric-value roi">{Math.round(animatedWorkflows)}</span>
                            </div>
                            <div className="metric">
                                <span className="metric-label">{copy.artifacts}</span>
                                <span className="metric-value burn">{Math.round(animatedArtifacts)}</span>
                            </div>
                        </div>
                    </div>
                </aside>
            </div>

            <div className="hud-dock hud-dock-right">
                <div className="hud-toggle-stack">
                    <button
                        type="button"
                        className={`hud-toggle ${rightPanel === 'overview' ? 'open' : ''} ${controlPlane.connectionState}`}
                        onClick={() => toggleRightPanel('overview')}
                        aria-expanded={rightPanel === 'overview'}
                    >
                        <span className="hud-toggle-label">{copy.ops}</span>
                        <strong className="hud-toggle-value">{snapshot?.counts.agents ?? 0}</strong>
                        <span className="hud-toggle-caption">{overviewToggleCaption}</span>
                    </button>

                    <button
                        type="button"
                        className={`hud-toggle ${rightPanel === 'nav' ? 'open' : ''} ${currentFloorTone}`}
                        onClick={() => toggleRightPanel('nav')}
                        aria-expanded={rightPanel === 'nav'}
                    >
                        <span className="hud-toggle-label">{copy.floors}</span>
                        <strong className="hud-toggle-value">{currentFloorLabel}</strong>
                        <span className="hud-toggle-caption">{floorToggleCaption}</span>
                    </button>
                </div>

                <aside className={`hud-drawer hud-drawer-right ${rightPanel ? 'open' : 'closed'}`}>
                    {rightPanel === 'overview' ? (
                        <div className="overview-panel">
                            <div className="drawer-header">
                                <div className="drawer-title-wrap">
                                    <span className="drawer-kicker">{copy.controlPlaneSnapshot}</span>
                                    <div className="overview-company">{snapshot?.company.name ?? copy.snapshotUnavailable}</div>
                                    <div className="overview-meta">
                                        {translateModeLabel(snapshot?.mode || 'repo-global', language)} / {formatPath(snapshot?.company_root || snapshot?.repo_root)}
                                    </div>
                                </div>
                                <button type="button" className="drawer-close" onClick={() => setRightPanel(null)}>
                                    {copy.hide}
                                </button>
                            </div>

                            <div className="overview-status-line">
                                <span className={`connection-badge ${controlPlane.connectionState}`}>{connectionLabel}</span>
                                <span className={`status-pill ${currentFloorTone}`}>{currentFloorStatusLabel}</span>
                            </div>

                            <div className="overview-sync-grid">
                                <div className="overview-sync-card">
                                    <span className="overview-sync-label">{copy.clientLoop}</span>
                                    <strong className="overview-sync-headline">{translateStatusReason(controlPlane.syncHeadline, language)}</strong>
                                    <span className="overview-sync-detail">{translateStatusReason(controlPlane.syncDetail, language)}</span>
                                </div>
                                <div className="overview-sync-card">
                                    <span className="overview-sync-label">{copy.snapshotFreshness}</span>
                                    <strong className="overview-sync-headline">{translateStatusReason(controlPlane.snapshotHeadline, language)}</strong>
                                    <span className="overview-sync-detail">{translateStatusReason(controlPlane.snapshotDetail, language)}</span>
                                </div>
                            </div>

                            <div className="overview-stats">
                                <div className="overview-stat-card">
                                    <span className="overview-stat-label">{copy.agents}</span>
                                    <strong className="overview-stat-value">{snapshot?.counts.agents ?? 0}</strong>
                                </div>
                                <div className="overview-stat-card">
                                    <span className="overview-stat-label">{copy.workflows}</span>
                                    <strong className="overview-stat-value">{snapshot?.counts.workflows ?? 0}</strong>
                                </div>
                                <div className="overview-stat-card">
                                    <span className="overview-stat-label">{copy.hotDepartments}</span>
                                    <strong className="overview-stat-value">{controlPlane.hotDepartmentCount}</strong>
                                </div>
                                <div className="overview-stat-card">
                                    <span className="overview-stat-label">{copy.blockers}</span>
                                    <strong className="overview-stat-value">{controlPlane.blockedCount}</strong>
                                </div>
                            </div>

                            <div className="signal-section">
                                <div className="signal-section-header">
                                    <span>{copy.recentRuns}</span>
                                    <span>{snapshot?.counts.runs ?? 0}</span>
                                </div>
                                {controlPlane.recentRuns.length > 0 ? (
                                    controlPlane.recentRuns.map((run) => (
                                        <div className={`signal-row ${run.tone}`} key={run.runId}>
                                            <div className="signal-main">
                                                <span className="signal-primary">{run.runLabel}</span>
                                                <span className="signal-secondary">
                                                    {run.departmentLabel} / {translateDelimitedLabel(run.phaseLabel, language)}
                                                </span>
                                            </div>
                                            <div className="signal-metrics">
                                                <span>{translateDelimitedLabel(run.reviewLabel, language)}</span>
                                                <span>{language === 'zh' ? `${run.agentCount} ${copy.agents}` : `${run.agentCount} ${copy.agents}`}</span>
                                                <span>{translateAgeLabel(run.ageLabel, language)}</span>
                                            </div>
                                        </div>
                                    ))
                                ) : (
                                    <div className="empty-state">{copy.emptyRuns}</div>
                                )}
                            </div>

                            <div className="signal-section">
                                <div className="signal-section-header">
                                    <span>{copy.topAgents}</span>
                                    <span>{controlPlane.topAgents.length}</span>
                                </div>
                                {controlPlane.topAgents.length > 0 ? (
                                    controlPlane.topAgents.map((agent) => (
                                        <div className={`signal-row ${agent.tone}`} key={agent.agentId}>
                                            <div className="signal-main">
                                                <span className="signal-primary">{agent.agentId}</span>
                                                <span className="signal-secondary">{agent.departmentLabel} / {agent.recentRunLabel}</span>
                                            </div>
                                            <div className="signal-metrics">
                                                <span>{translateAgentToneLabel(agent.tone, language)}</span>
                                                <span>{agent.qualityLabel}</span>
                                                <span>{translateAgeLabel(agent.recentAgeLabel, language)}</span>
                                            </div>
                                        </div>
                                    ))
                                ) : (
                                    <div className="empty-state">{copy.emptyPerformance}</div>
                                )}
                            </div>
                        </div>
                    ) : (
                        <div className="nav-panel">
                            <div className="drawer-header">
                                <div className="drawer-title-wrap">
                                    <span className="drawer-kicker">{copy.towerRouting}</span>
                                    <strong className="drawer-title">{copy.floorIndex}</strong>
                                    <span className="drawer-subtitle">
                                        F{currentFloorLabel} / {controlPlane.currentFloor.sectorName}
                                    </span>
                                </div>
                                <button type="button" className="drawer-close" onClick={() => setRightPanel(null)}>
                                    {copy.hide}
                                </button>
                            </div>

                            <div className="nav-panel-summary">
                                <span className={`status-pill ${currentFloorTone}`}>{currentFloorStatusLabel}</span>
                                <span>{translateActivityLabel(controlPlane.currentFloor.latestActivityLabel, language)}</span>
                            </div>

                            <div className="floor-nav" ref={navRef}>
                                <div className="floor-nav-track">
                                    {visibleFloors.map((floor) => {
                                        const isActive = floor === currentFloor
                                        const isNear = Math.abs(floor - currentFloor) <= 1
                                        const isLandmark = floor === totalFloors || floor === 1 || floor % 10 === 0
                                        const floorState = controlPlane.floorsByNumber[floor]

                                        return (
                                            <button
                                                key={floor}
                                                type="button"
                                                className={`floor-btn ${isActive ? 'active' : ''} ${isNear ? 'near' : ''} ${isLandmark ? 'landmark' : ''} state-${floorState?.state ?? 'idle'}`}
                                                onClick={() => goToFloor(floor)}
                                                onMouseEnter={() => setHoveredFloor(floor)}
                                                onMouseLeave={() => setHoveredFloor(null)}
                                                title={`F${floor} - ${floorState?.shortCode ?? floor}`}
                                            >
                                                <span className="floor-btn-status-dot" />
                                                <span className="floor-btn-num">{floor}</span>
                                                {(hoveredFloor === floor || isActive) && (
                                                    <span className="floor-btn-label">
                                                        {floorState?.shortCode ?? floor}
                                                        <span className="floor-btn-meta">
                                                            {translateDepartmentStateLabel(floorState?.state ?? 'idle', language)}
                                                        </span>
                                                    </span>
                                                )}
                                            </button>
                                        )
                                    })}
                                </div>
                            </div>
                        </div>
                    )}
                </aside>
            </div>

            <div className={`scroll-hint ${rightPanel === 'nav' ? 'muted' : ''}`}>
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <path d="M12 5v14M5 12l7 7 7-7" />
                </svg>
                {copy.scrollHint(totalFloors)}
            </div>
        </div>
    )
}
