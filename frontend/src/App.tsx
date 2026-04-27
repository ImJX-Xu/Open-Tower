import { Suspense, useEffect, useMemo, useRef } from 'react'
import { Canvas } from '@react-three/fiber'
import { useElevator } from './hooks/useElevator'
import { useOpentowerOrg } from './hooks/useOpentowerOrg'
import { useBackgroundMusic } from './hooks/useBackgroundMusic'
import { useOpentowerSnapshot } from './hooks/useOpentowerSnapshot'
import { UiLanguageProvider, useCreateUiLanguageState } from './hooks/useUiLanguage'
import { buildAgentPlacements, buildDepartmentBands } from './utils/departmentScene'
import { buildControlPlaneModel } from './utils/controlPlane'
import { localizeBuildingSubtitle } from './utils/uiCopy'
import Scene from './components/Scene'
import HUD from './components/ui/HUD'
import { buildingName } from './utils/floorConfig'

export default function App() {
    const elevator = useElevator()
    const orgState = useOpentowerOrg()
    const snapshotState = useOpentowerSnapshot()
    const autoFocusRef = useRef(false)
    const uiLanguage = useCreateUiLanguageState()
    useBackgroundMusic('/The_Last_Relay_Click.opus')

    const departmentBands = useMemo(
        () => buildDepartmentBands(orgState.company?.departments ?? []),
        [orgState.company?.departments],
    )
    const agentsByFloor = useMemo(
        () => buildAgentPlacements(departmentBands, orgState.agents),
        [departmentBands, orgState.agents],
    )
    const controlPlane = useMemo(
        () => buildControlPlaneModel({
            totalFloors: elevator.totalFloors,
            currentFloor: elevator.currentFloor,
            departmentBands,
            company: orgState.company,
            agents: orgState.agents,
            snapshot: snapshotState.snapshot,
            loading: snapshotState.loading || orgState.loading,
            refreshing: snapshotState.refreshing || orgState.refreshing,
            error: snapshotState.error || orgState.error,
            lastSyncedAt: snapshotState.lastSyncedAt,
        }),
        [
            departmentBands,
            elevator.currentFloor,
            elevator.totalFloors,
            orgState.agents,
            orgState.company,
            orgState.error,
            orgState.loading,
            orgState.refreshing,
            snapshotState.error,
            snapshotState.lastSyncedAt,
            snapshotState.loading,
            snapshotState.refreshing,
            snapshotState.snapshot,
        ],
    )

    useEffect(() => {
        const companyName = snapshotState.snapshot?.company.name?.trim()
        document.title = companyName
            ? `${buildingName} | ${companyName}`
            : `${buildingName} | ${localizeBuildingSubtitle(uiLanguage.language)}`
    }, [snapshotState.snapshot?.company.name, uiLanguage.language])

    useEffect(() => {
        if (autoFocusRef.current || elevator.currentFloor !== 1 || !snapshotState.snapshot) {
            return
        }
        const rankedDepartments = Object.values(controlPlane.departmentsById)
        if (rankedDepartments.length === 0) {
            return
        }
        const prioritizedDepartments = rankedDepartments
            .sort((left, right) => {
                const priority = (status: string) => {
                    if (status === 'blocked') {
                        return 3
                    }
                    if (status === 'warning') {
                        return 2
                    }
                    if (status === 'active') {
                        return 1
                    }
                    return 0
                }
                const priorityDelta = priority(right.status) - priority(left.status)
                if (priorityDelta !== 0) {
                    return priorityDelta
                }
                if (right.hotAgentCount !== left.hotAgentCount) {
                    return right.hotAgentCount - left.hotAgentCount
                }
                if (right.recentRunCount !== left.recentRunCount) {
                    return right.recentRunCount - left.recentRunCount
                }
                return right.topAgentCount - left.topAgentCount
            })
        const targetDepartment = prioritizedDepartments[0]
        if (!targetDepartment || (targetDepartment.status === 'idle' && targetDepartment.recentRunCount === 0)) {
            autoFocusRef.current = true
            return
        }
        autoFocusRef.current = true
        const [start, end] = targetDepartment.floorRange
        elevator.snapToFloor(Math.round((start + end) / 2))
    }, [controlPlane.departmentsById, elevator, elevator.currentFloor, snapshotState.snapshot])

    return (
        <UiLanguageProvider value={uiLanguage}>
            <div className="canvas-container">
                <Canvas
                    gl={{
                        antialias: true,
                        alpha: false,
                        powerPreference: 'high-performance',
                        stencil: false,
                        depth: true,
                    }}
                    camera={{
                        fov: 50,
                        near: 0.1,
                        far: 200,
                        position: [0, 2.5, 16],
                    }}
                    dpr={[0.8, 1.2]}
                    style={{ background: '#020208' }}
                >
                    <Suspense fallback={null}>
                        <Scene
                            elevator={elevator}
                            departmentBands={departmentBands}
                            agentsByFloor={agentsByFloor}
                            floorsByNumber={controlPlane.floorsByNumber}
                            agentStatesById={controlPlane.agentStatesById}
                            departmentsById={controlPlane.departmentsById}
                        />
                    </Suspense>
                </Canvas>
            </div>
            <HUD
                elevator={elevator}
                snapshot={snapshotState.snapshot}
                controlPlane={controlPlane}
                onRefreshSnapshot={snapshotState.refresh}
            />
        </UiLanguageProvider>
    )
}
