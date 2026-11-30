import React, { useState, useCallback, useMemo } from 'react';
import { Plus } from 'lucide-react';
import { TransformWrapper, TransformComponent } from 'react-zoom-pan-pinch';
import {
    DndContext,
    DragOverlay,
    PointerSensor,
    useSensor,
    useSensors,
    pointerWithin,
    rectIntersection,
} from '@dnd-kit/core';
import { createShootingDay } from '../../services/apiService';
import DayColumn from './DayColumn';
import ScheduleSceneCard from './ScheduleSceneCard';
import SelectionSummary from './SelectionSummary';
import { useToast } from '../../context/ToastContext';

// Custom collision: try pointerWithin first (works for empty droppable
// containers), then fall back to rectIntersection for sortable items.
function kanbanCollision(args) {
    const pointerHits = pointerWithin(args);
    if (pointerHits.length > 0) {
        // Prefer sortable items (scene cards) over container droppables
        const sortableHit = pointerHits.find(h => !String(h.id).startsWith('day-'));
        if (sortableHit) return [sortableHit];
        // Otherwise return the container (empty column)
        return [pointerHits[0]];
    }
    // Fallback to rect intersection
    return rectIntersection(args);
}

const ScheduleKanban = ({ scheduleId, days, onMove, dirty, locked, runInstant, refreshDays, zoomApiRef, conflictDayIds, conflictScenes, acknowledgedScenes, onResolve, onOpenCallSheet }) => {
    const toast = useToast();
    const [activeItem, setActiveItem] = useState(null);
    const [selectedSceneIds, setSelectedSceneIds] = useState(new Set());
    const [isDragging, setIsDragging] = useState(false);

    const toggleSelect = useCallback((sceneId) => {
        setSelectedSceneIds(prev => {
            const next = new Set(prev);
            if (next.has(sceneId)) next.delete(sceneId);
            else next.add(sceneId);
            return next;
        });
    }, []);

    const clearSelection = useCallback(() => setSelectedSceneIds(new Set()), []);

    const sensors = useSensors(
        useSensor(PointerSensor, { activationConstraint: { distance: 5 } })
    );

    // rowId (shooting_day_scenes.id) → { dayId, row }
    const rowMap = useMemo(() => {
        const map = {};
        days.forEach(day => {
            (day.scenes || []).forEach(row => {
                map[row.id] = { dayId: day.id, row };
            });
        });
        return map;
    }, [days]);

    const handleDragStart = useCallback((event) => {
        const info = rowMap[event.active.id];
        if (info) setActiveItem(info.row);
        setIsDragging(true);
    }, [rowMap]);

    const handleDragEnd = useCallback((event) => {
        const { active, over } = event;
        setActiveItem(null);
        setIsDragging(false);

        if (locked || !over || active.id === over.id) return;

        const sourceDayId = rowMap[active.id]?.dayId;
        if (!sourceDayId) return;

        // Dropped on a column rather than a card: append (no-op on its own column).
        if (String(over.id).startsWith('day-')) {
            const targetDayId = String(over.id).replace('day-', '');
            if (targetDayId !== sourceDayId) onMove([active.id], targetDayId, null);
            return;
        }

        const targetDayId = rowMap[over.id]?.dayId;
        if (!targetDayId) return;
        const target = days.find(d => d.id === targetDayId);
        onMove([active.id], targetDayId, target.scenes.findIndex(row => row.id === over.id));
    }, [locked, rowMap, days, onMove]);

    const handleAddDay = async () => {
        try {
            await createShootingDay(scheduleId, [], '');
            await refreshDays();
        } catch (err) {
            console.error('Failed to create day:', err);
            toast.error('Add Day Failed', 'Could not create a new day.');
        }
    };

    const handleBulkMove = useCallback((targetDayId, rowIds) => {
        onMove(rowIds.filter(id => rowMap[id] && rowMap[id].dayId !== targetDayId), targetDayId, null);
        clearSelection();
    }, [rowMap, onMove, clearSelection]);

    return (
        <DndContext
            sensors={sensors}
            collisionDetection={kanbanCollision}
            onDragStart={handleDragStart}
            onDragEnd={handleDragEnd}
        >
            <div className="kanban-board">
                <TransformWrapper
                    ref={(ref) => { if (zoomApiRef) zoomApiRef.current = ref; }}
                    initialScale={1}
                    minScale={0.2}
                    maxScale={2.5}
                    wheel={{ step: 0.08, smoothStep: 0.004 }}
                    panning={{
                        disabled: isDragging,
                        velocityDisabled: true,
                    }}
                    doubleClick={{ disabled: true }}
                    limitToBounds={false}
                    wrapperStyle={{ width: '100%', height: '100%' }}
                >
                    <TransformComponent
                        wrapperStyle={{ width: '100%', height: '100%', overflow: 'visible' }}
                        contentStyle={{ willChange: 'transform' }}
                    >
                        <div className="kanban-columns">
                            {days.map(day => (
                                <DayColumn
                                    key={day.id}
                                    day={day}
                                    hasConflict={conflictDayIds?.has(day.id)}
                                    conflictScenes={conflictScenes}
                                    acknowledgedScenes={acknowledgedScenes}
                                    onResolve={onResolve}
                                    refreshDays={refreshDays}
                                    dirty={dirty}
                                    locked={locked}
                                    runInstant={runInstant}
                                    selectedSceneIds={selectedSceneIds}
                                    onToggleSelect={toggleSelect}
                                    onOpenCallSheet={onOpenCallSheet}
                                />
                            ))}

                            {/* Add Day column */}
                            <div className="kanban-add-col">
                                <button className="kanban-add-day-btn" onClick={handleAddDay}>
                                    <Plus size={18} />
                                    <span>Add Day</span>
                                </button>
                            </div>
                        </div>
                    </TransformComponent>
                </TransformWrapper>
            </div>

            <DragOverlay dropAnimation={null}>
                {activeItem ? (
                    <div className="schedule-scene-card-overlay">
                        <ScheduleSceneCard
                            dayScene={activeItem}
                            onRemove={() => {}}
                            isDragOverlay
                            conflict={conflictScenes?.get(activeItem.scene_id)}
                            acknowledged={acknowledgedScenes?.get(activeItem.scene_id)}
                        />
                    </div>
                ) : null}
            </DragOverlay>

            {selectedSceneIds.size > 0 && (
                <SelectionSummary
                    days={days}
                    selectedSceneIds={selectedSceneIds}
                    onClear={clearSelection}
                    onBulkMove={locked ? undefined : handleBulkMove}
                />
            )}
        </DndContext>
    );
};

export default ScheduleKanban;
