'use client'

import { useMemo } from 'react'
import { Text } from '@react-three/drei'
import Cubicle from './Cubicle'
import { useUiLanguage } from '../hooks/useUiLanguage'
import type { AgentPlacement, DepartmentBand } from '../utils/departmentScene'
import type { AgentVisualState, DepartmentSummary, DepartmentState, FloorVisualState } from '../utils/controlPlane'
import {
    getUiCopy,
    localizeFloorName,
    sceneTextFont,
    translateDelimitedLabel,
    translateDepartmentStateLabel,
    translateStatusReason,
} from '../utils/uiCopy'

interface FloorProps {
    floorIndex: number
    yPosition: number
    floorActive: boolean
    departmentBand: DepartmentBand | null
    departmentSummary: DepartmentSummary | null
    floorState: FloorVisualState | null
    agents: AgentPlacement[]
    agentStatesById: Record<string, AgentVisualState>
}

const COLS = 8
const ROWS = 3
const CUBICLE_W = 2.0
const CUBICLE_D = 2.5
const FLOOR_HEIGHT = 4.0
const AGENT_SEAT_ORDER: Array<{ row: number; col: number }> = [
    { row: 2, col: 3 },
    { row: 2, col: 4 },
    { row: 2, col: 2 },
    { row: 2, col: 5 },
    { row: 1, col: 3 },
    { row: 1, col: 4 },
    { row: 2, col: 1 },
    { row: 2, col: 6 },
    { row: 1, col: 2 },
    { row: 1, col: 5 },
    { row: 0, col: 3 },
    { row: 0, col: 4 },
    { row: 2, col: 0 },
    { row: 2, col: 7 },
    { row: 1, col: 1 },
    { row: 1, col: 6 },
]

const STATUS_COLORS: Record<DepartmentState, string> = {
    active: '#00ff88',
    warning: '#ffaa00',
    blocked: '#ff5f7a',
    idle: '#00f5ff',
}

export default function Floor({
    floorIndex,
    yPosition,
    floorActive,
    departmentBand,
    departmentSummary,
    floorState,
    agents,
    agentStatesById,
}: FloorProps) {
    const { language } = useUiLanguage()
    const copy = getUiCopy(language)
    const textFont = sceneTextFont(language)
    const totalWidth = COLS * CUBICLE_W
    const totalDepth = ROWS * CUBICLE_D

    const cubicles = useMemo(() => {
        const items: Array<{
            key: string
            position: [number, number, number]
            col: number
            row: number
        }> = []
        for (let row = 0; row < ROWS; row += 1) {
            for (let col = 0; col < COLS; col += 1) {
                items.push({
                    key: `c-${floorIndex}-${row}-${col}`,
                    position: [
                        (col - (COLS - 1) / 2) * CUBICLE_W,
                        0,
                        (row - (ROWS - 1) / 2) * CUBICLE_D,
                    ],
                    col,
                    row,
                })
            }
        }
        return items
    }, [floorIndex])

    const agentsBySeat = useMemo(() => {
        const entries = new Map<string, AgentPlacement>()
        agents.slice(0, AGENT_SEAT_ORDER.length).forEach((agent, index) => {
            const seat = AGENT_SEAT_ORDER[index]
            entries.set(`${seat.row}:${seat.col}`, agent)
        })
        return entries
    }, [agents])

    const state = floorState?.state ?? 'idle'
    const stateColor = STATUS_COLORS[state]
    const titleColor = state === 'idle'
        ? departmentBand?.accentColor ?? stateColor
        : stateColor
    const floorTitle = departmentBand
        ? `F${floorIndex} / ${departmentBand.departmentLabel || departmentBand.departmentName}`
        : `F${floorIndex} / ${localizeFloorName(floorIndex, language)}`
    const floorSubtitle = departmentBand
        ? `${translateDepartmentStateLabel(departmentSummary?.status ?? 'idle', language)} / ${agents.length} ${copy.agents} / ${copy.owner} ${departmentBand.owner}`
        : translateStatusReason('AMBIENT OFFICE GRID', language)
    const floorDetail = departmentSummary
        ? `${departmentSummary.latestRunLabel} / ${translateDelimitedLabel(departmentSummary.latestReviewLabel, language)} / ${departmentSummary.hotAgentCount} ${copy.hot}`
        : translateStatusReason(floorState?.stateReason ?? 'SCENIC BACKGROUND', language)

    return (
        <group position={[0, yPosition, 0]}>
            <mesh position={[0, -0.06, 0]}>
                <boxGeometry args={[totalWidth + 1, 0.12, totalDepth + 1]} />
                <meshStandardMaterial color="#060610" roughness={0.6} metalness={0.7} />
            </mesh>

            <mesh position={[0, 0.02, totalDepth / 2 + 0.3]}>
                <boxGeometry args={[totalWidth * 0.9, 0.04, 0.06]} />
                <meshStandardMaterial color="#000" emissive={titleColor} emissiveIntensity={floorActive ? 0.85 : 0.35} />
            </mesh>
            <mesh position={[0, 0.02, -totalDepth / 2 - 0.3]}>
                <boxGeometry args={[totalWidth * 0.9, 0.04, 0.06]} />
                <meshStandardMaterial color="#000" emissive={stateColor} emissiveIntensity={floorActive ? 0.55 : 0.18} />
            </mesh>

            <mesh position={[0, FLOOR_HEIGHT - 0.06, 0]}>
                <boxGeometry args={[totalWidth + 1, 0.12, totalDepth + 1]} />
                <meshStandardMaterial color="#060610" roughness={0.8} metalness={0.4} />
            </mesh>

            {Array.from({ length: 4 }, (_, i) => {
                const xPos = (i - 1.5) * (CUBICLE_W * 2)
                return (
                    <mesh key={`light-${i}`} position={[xPos, FLOOR_HEIGHT - 0.12, 0]}>
                        <boxGeometry args={[0.15, 0.06, totalDepth * 0.9]} />
                        <meshStandardMaterial color="#ffffff" emissive="#aabbff" emissiveIntensity={0.8} />
                    </mesh>
                )
            })}

            <mesh position={[-totalWidth / 2 - 0.45, FLOOR_HEIGHT / 2, 0]}>
                <boxGeometry args={[0.05, 0.5, 0.8]} />
                <meshStandardMaterial
                    color="#000000"
                    emissive={floorActive ? titleColor : '#002233'}
                    emissiveIntensity={floorActive ? 1.2 : 0.2}
                />
            </mesh>

            <mesh position={[totalWidth / 2 + 0.3, FLOOR_HEIGHT / 2, 0]}>
                <boxGeometry args={[0.08, FLOOR_HEIGHT - 0.2, totalDepth * 0.95]} />
                <meshStandardMaterial
                    color="#04050b"
                    emissive={stateColor}
                    emissiveIntensity={state === 'active' ? 0.95 : state === 'warning' ? 0.65 : state === 'blocked' ? 0.85 : 0.25}
                />
            </mesh>

            <group position={[0, FLOOR_HEIGHT / 2, totalDepth / 2 + 1.5]}>
                <mesh position={[0, 0, -0.05]}>
                    <boxGeometry args={[6.2, 1.5, 0.02]} />
                    <meshStandardMaterial color="#050508" transparent opacity={0.7} />
                </mesh>
                <Text
                    position={[0, 0.46, 0]}
                    fontSize={0.35}
                    font={textFont}
                    color={titleColor}
                    anchorX="center"
                    anchorY="top"
                    letterSpacing={0.08}
                    maxWidth={5.2}
                    lineHeight={1.05}
                    textAlign="center"
                >
                    {floorTitle}
                </Text>
                <Text
                    position={[0, 0.08, 0]}
                    fontSize={0.14}
                    font={textFont}
                    color="white"
                    anchorX="center"
                    anchorY="top"
                    letterSpacing={0.03}
                    fillOpacity={0.75}
                    maxWidth={5.2}
                    lineHeight={1.2}
                    textAlign="center"
                >
                    {floorSubtitle}
                </Text>
                <Text
                    position={[0, -0.28, 0]}
                    fontSize={0.12}
                    font={textFont}
                    color={stateColor}
                    anchorX="center"
                    anchorY="top"
                    letterSpacing={0.025}
                    fillOpacity={0.95}
                    maxWidth={5.2}
                    lineHeight={1.18}
                    textAlign="center"
                >
                    {floorDetail}
                </Text>
            </group>

            {cubicles.map((c) => {
                const agent = agentsBySeat.get(`${c.row}:${c.col}`) ?? null
                const agentState = agent ? agentStatesById[agent.agent_id] ?? null : null
                return (
                    <Cubicle
                        key={c.key}
                        position={c.position}
                        col={c.col}
                        row={c.row}
                        floorIndex={floorIndex}
                        floorActive={floorActive}
                        agent={agent}
                        agentState={agentState}
                        accentColor={departmentBand?.accentColor ?? null}
                        agentMode={Boolean(departmentBand)}
                        floorState={state}
                    />
                )
            })}
        </group>
    )
}

export { FLOOR_HEIGHT }
