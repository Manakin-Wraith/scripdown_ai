import { useState, useEffect, useCallback } from 'react';
import { listProductionCallSheets, listProductionSidesStatuses } from '../../services/apiService';
import SidesButton from './SidesButton';
import CallSheetEditor from '../schedule/CallSheetEditor';
import { Spinner } from '../ui';
import './ProductionCallSheetTab.css';

const STATUS_LABELS = { draft: 'Draft', published: 'Published' };

const formatDate = (value) => (value
    ? new Date(`${value}T00:00:00`).toLocaleDateString(undefined, {
        weekday: 'short', day: 'numeric', month: 'short', year: 'numeric',
    })
    : 'No date');

/** Every shoot day in the production, with its call sheet. Click a row to open it. */
export default function ProductionCallSheetList({ productionId }) {
    const [days, setDays] = useState(null);
    const [error, setError] = useState(null);
    const [open, setOpen] = useState(null);
    const [sidesStatuses, setSidesStatuses] = useState({});

    const load = useCallback(async () => {
        try {
            const res = await listProductionCallSheets(productionId);
            setDays(res.days || []);
            setError(null);
        } catch (err) {
            setError(err.response?.data?.error || 'Could not load the call sheets.');
        }
    }, [productionId]);

    // Sides status is a nicety: a failure leaves the buttons without a badge.
    const loadSides = useCallback(async () => {
        try {
            const res = await listProductionSidesStatuses(productionId);
            setSidesStatuses(res.statuses || {});
        } catch {
            setSidesStatuses({});
        }
    }, [productionId]);

    useEffect(() => { load(); loadSides(); }, [load, loadSides]);

    const close = () => {
        setOpen(null);
        load(); // the sheet may have been created or published
        loadSides();
    };

    // Name the script and schedule only when there is more than one to tell apart.
    const showSchedule = new Set((days || []).map((d) => d.schedule_id)).size > 1;

    return (
        <div className="cst-tab">
            <div className="cst-panel">
                <div className="cst-panel-head"><h4>Call sheets</h4></div>
                {error && <p className="cst-error">{error}</p>}
                {!error && days === null && <Spinner size={24} />}
                {!error && days?.length === 0 && (
                    <p className="cst-intro">No shoot days yet. Add days to a script&rsquo;s schedule first.</p>
                )}
                {days?.map((d) => (
                    <div key={d.day_id} className="cst-day-row">
                        <button type="button" className="cst-day" onClick={() => setOpen(d)}>
                            <strong>Day {d.day_number}</strong>
                            <span>{formatDate(d.shoot_date)}</span>
                            <span className="cst-day-schedule">
                                {showSchedule ? `${d.script_title} · ${d.schedule_name}` : ''}
                            </span>
                            <span className={`cst-status cst-status-${d.status || 'none'}`}>
                                {STATUS_LABELS[d.status] || 'Not started'}
                            </span>
                        </button>
                        <SidesButton dayId={d.day_id} status={sidesStatuses[d.day_id]} onChanged={loadSides} />
                    </div>
                ))}
            </div>

            {open && (
                <CallSheetEditor
                    dayId={open.day_id}
                    dayNumber={open.day_number}
                    scriptId={open.script_id}
                    onClose={close}
                />
            )}
        </div>
    );
}
