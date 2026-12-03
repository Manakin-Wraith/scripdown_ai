import React, { useState, useMemo, useRef } from 'react';
import { Trash2, FileText, Users, MapPin, CalendarDays, ClipboardList } from 'lucide-react';
import { useConfirmDialog } from '../../context/ConfirmDialogContext';
import { SortableContext, verticalListSortingStrategy } from '@dnd-kit/sortable';
import { useDroppable } from '@dnd-kit/core';
import { removeSceneFromDay, deleteShootingDay, updateShootingDay, getSidesStatus } from '../../services/apiService';
import SidesButton from '../productions/SidesButton';
import ScheduleSceneCard from './ScheduleSceneCard';
import { UNSAVED_HINT } from './unsavedHint';
import { formatEighths, getSceneEighths } from '../../utils/sceneUtils';
import { locationKey } from '../../utils/locationKey';
import { useToast } from '../../context/ToastContext';

const DayColumn = ({ day, hasConflict, conflictScenes, acknowledgedScenes, onResolve, refreshDays, dirty, locked, runInstant, selectedSceneIds, onToggleSelect, onOpenCallSheet }) => {
    const [editingDate, setEditingDate] = useState(false);
    const [localDate, setLocalDate] = useState(day.shoot_date || '');
    const dateInputRef = useRef(null);
    const { confirm } = useConfirmDialog();
    const toast = useToast();
    const [sidesStatus, setSidesStatus] = useState(undefined);

    // Fetched when the Sides menu opens, not on mount (one request per column otherwise).
    const loadSidesStatus = async () => {
        try {
            const res = await getSidesStatus(day.id);
            setSidesStatus(res.status);
        } catch {
            setSidesStatus(undefined);
        }
    };

    const scenes = (day.scenes || []).map(ds => ({
        ...ds,
        scene: ds.scenes || ds.scene || {},
    }));

    const sceneIds = useMemo(() => scenes.map(ds => ds.id), [scenes]);

    // Make the column body a droppable target (for empty columns)
    const { setNodeRef: setDropRef, isOver } = useDroppable({
        id: `day-${day.id}`,
    });

    // Stats (exclude omitted scenes)
    const activeScenes = scenes.filter(ds => !ds.scene?.is_omitted);
    const totalEighths = activeScenes.reduce((sum, ds) => sum + getSceneEighths(ds.scene), 0);

    const uniqueLocations = new Set(
        activeScenes.map(ds => ds.scene && locationKey(ds.scene)).filter(Boolean)
    );

    const uniqueCharacters = new Set();
    activeScenes.forEach(ds => {
        const chars = ds.scene?.characters;
        if (Array.isArray(chars)) {
            chars.forEach(c => {
                const name = typeof c === 'string' ? c : c?.name;
                if (name) uniqueCharacters.add(name);
            });
        }
    });

    const handleRemoveScene = async (sceneId) => {
        try {
            await runInstant(async () => {
                await removeSceneFromDay(day.id, sceneId);
                await refreshDays();
            });
        } catch (err) {
            console.error('Failed to remove scene:', err);
            toast.error('Remove Failed', 'Could not remove the scene from this day.');
        }
    };

    const handleDeleteDay = async () => {
        const ok = await confirm({
            title: 'Delete Day?',
            message: `Day ${day.day_number} will be deleted and all its scenes unscheduled.`,
            variant: 'danger'
        });
        if (!ok) return;
        try {
            await runInstant(async () => {
                await deleteShootingDay(day.id);
                await refreshDays();
            });
        } catch (err) {
            console.error('Failed to delete day:', err);
            toast.error('Delete Failed', 'Could not delete the day.');
        }
    };

    const handleSaveDate = async (value) => {
        setEditingDate(false);
        const trimmed = (value || '').trim();
        if (trimmed === (day.shoot_date || '')) return;
        setLocalDate(trimmed);
        try {
            await updateShootingDay(day.id, { shoot_date: trimmed || null });
            await refreshDays();
        } catch (err) {
            console.error('Failed to update shoot date:', err);
            setLocalDate(day.shoot_date || '');
            toast.error('Update Failed', 'Could not update the shoot date.');
        }
    };

    const formatDisplayDate = (dateStr) => {
        if (!dateStr) return null;
        try {
            return new Date(dateStr + 'T00:00:00').toLocaleDateString(undefined, {
                month: 'short', day: 'numeric', year: 'numeric',
            });
        } catch {
            return dateStr;
        }
    };

    const statusClass = day.status === 'confirmed' ? 'confirmed' : day.status === 'wrapped' ? 'wrapped' : '';

    return (
        <div className={`kanban-column ${statusClass}`}>
            {/* Column header */}
            <div className="kanban-col-header">
                <div className="kanban-col-title">
                    <span className="kanban-day-number">
                        Day {day.day_number}
                        {hasConflict && (
                            <span className="day-conflict-dot" aria-label="Has an availability conflict" />
                        )}
                    </span>
                </div>
                <div className="kanban-col-actions">
                    <span className="kanban-scene-count">{scenes.length}</span>
                    <SidesButton dayId={day.id} status={sidesStatus} onOpen={loadSidesStatus} onChanged={loadSidesStatus} compact />
                    <button
                        className="kanban-call-sheet-btn"
                        onClick={() => onOpenCallSheet?.(day)}
                        title="Call sheet for this day"
                    >
                        <ClipboardList size={13} />
                    </button>
                    <button
                        className="kanban-delete-day"
                        onClick={handleDeleteDay}
                        disabled={dirty}
                        title={dirty ? UNSAVED_HINT : 'Delete this day'}
                    >
                        <Trash2 size={13} />
                    </button>
                </div>
                <div className="kanban-col-date-row">
                    {editingDate ? (
                        <input
                            ref={dateInputRef}
                            type="date"
                            className="kanban-date-input"
                            defaultValue={localDate}
                            autoFocus
                            onBlur={e => handleSaveDate(e.target.value)}
                            onKeyDown={e => {
                                if (e.key === 'Enter') handleSaveDate(e.target.value);
                                if (e.key === 'Escape') setEditingDate(false);
                            }}
                        />
                    ) : (
                        <button
                            className="kanban-day-date-btn"
                            onClick={() => setEditingDate(true)}
                            disabled={dirty}
                            title={dirty ? UNSAVED_HINT : 'Set shoot date'}
                        >
                            <CalendarDays size={11} />
                            <span>{localDate ? formatDisplayDate(localDate) : 'Add date'}</span>
                        </button>
                    )}
                </div>
            </div>

            {/* Scene cards — sortable + droppable */}
            <SortableContext items={sceneIds} strategy={verticalListSortingStrategy}>
                <div
                    ref={setDropRef}
                    className={`kanban-col-body ${isOver ? 'kanban-col-over' : ''}`}
                >
                    {scenes.length === 0 ? (
                        <div className="kanban-col-empty">
                            Drop scenes here
                        </div>
                    ) : (
                        scenes.map(ds => (
                            <ScheduleSceneCard
                                key={ds.id}
                                dirty={dirty}
                                locked={locked}
                                dayScene={ds}
                                onRemove={() => handleRemoveScene(ds.scene_id)}
                                isSelected={selectedSceneIds?.has(ds.id)}
                                onToggleSelect={() => onToggleSelect?.(ds.id)}
                                conflict={conflictScenes?.get(ds.scene_id)}
                                acknowledged={acknowledgedScenes?.get(ds.scene_id)}
                                onResolve={(characterName) => onResolve?.(day.id, characterName)}
                            />
                        ))
                    )}
                </div>
            </SortableContext>

            {/* Column footer stats */}
            <div className="kanban-col-footer">
                <div className="kanban-stat" title="Page count">
                    <FileText size={12} />
                    <span>{totalEighths > 0 ? formatEighths(totalEighths) : '0'} pgs</span>
                </div>
                <div className="kanban-stat" title="Cast members">
                    <Users size={12} />
                    <span>{uniqueCharacters.size}</span>
                </div>
                <div className="kanban-stat" title="Locations">
                    <MapPin size={12} />
                    <span>{uniqueLocations.size}</span>
                </div>
            </div>
        </div>
    );
};

export default DayColumn;
