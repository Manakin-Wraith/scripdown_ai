import { useState, useRef, useEffect } from 'react';
import { downloadSides } from '../../services/apiService';
import { useToast } from '../../context/ToastContext';
import { sidesBadge, sidesDisabledReason } from './sidesStatus';
import './ProductionCallSheetTab.css';

const listScenes = (scenes) => scenes.join(', ');

/**
 * Sides button with a small download menu.
 * `status` may be undefined until loaded; `onOpen` fires each time the menu opens
 * (lets a parent fetch the status lazily); `onChanged` fires after a download so
 * the parent can refresh the status. `compact` renders an icon-sized trigger.
 */
export default function SidesButton({ dayId, status, onChanged, onOpen, compact = false }) {
    const toast = useToast();
    const [menuOpen, setMenuOpen] = useState(false);
    const [busy, setBusy] = useState(false);
    const wrapRef = useRef(null);
    const triggerRef = useRef(null);

    const badge = sidesBadge(status);
    const disabledReason = sidesDisabledReason(status);

    useEffect(() => {
        if (!menuOpen) return undefined;
        const onPointerDown = (e) => {
            if (wrapRef.current && !wrapRef.current.contains(e.target)) setMenuOpen(false);
        };
        const onKeyDown = (e) => {
            if (e.key === 'Escape') {
                setMenuOpen(false);
                triggerRef.current?.focus();
            }
        };
        document.addEventListener('mousedown', onPointerDown);
        document.addEventListener('keydown', onKeyDown);
        return () => {
            document.removeEventListener('mousedown', onPointerDown);
            document.removeEventListener('keydown', onKeyDown);
        };
    }, [menuOpen]);

    const toggle = () => {
        if (!menuOpen) onOpen?.();
        setMenuOpen((o) => !o);
    };

    const download = async (changedOnly) => {
        setMenuOpen(false);
        setBusy(true);
        try {
            const { unpaged, dropped } = await downloadSides(dayId, { changedOnly });
            const notes = [];
            if (unpaged.length) notes.push(`Scenes without page numbers were left out: ${listScenes(unpaged)}.`);
            if (dropped.length) notes.push(`Scenes dropped from these sides: ${listScenes(dropped)}.`);
            if (notes.length) toast.warning('Sides downloaded', notes.join(' '));
            else toast.success('Sides downloaded', 'The sides PDF has been saved.');
        } catch (err) {
            toast.error('Sides failed', err.response?.data?.error || 'Could not generate the sides.');
        } finally {
            setBusy(false);
            onChanged?.();
        }
    };

    return (
        <span className="cst-sides" ref={wrapRef}>
            <button
                ref={triggerRef}
                type="button"
                className={compact ? 'cst-sides-btn cst-sides-btn-compact' : 'cst-sides-btn'}
                onClick={toggle}
                disabled={busy || Boolean(disabledReason)}
                title={disabledReason || 'Download sides for this day'}
                aria-haspopup="menu"
                aria-expanded={menuOpen}
            >
                {busy ? 'Preparing...' : 'Sides'}
            </button>
            {badge && (compact
                ? <span className={`cst-sides-badge cst-sides-badge-${badge.tone}`} title={badge.label} aria-label={badge.label}>!</span>
                : <span className={`cst-sides-badge cst-sides-badge-${badge.tone}`}>{badge.label}</span>)}
            {menuOpen && (
                <div className="cst-sides-menu" role="menu">
                    {disabledReason ? (
                        <p className="cst-sides-note">{disabledReason}</p>
                    ) : (
                        <>
                            <button type="button" role="menuitem" className="cst-sides-item" onClick={() => download(false)} autoFocus>
                                Download all
                            </button>
                            {badge && (
                                <button type="button" role="menuitem" className="cst-sides-item" onClick={() => download(true)}>
                                    Download changed pages only
                                </button>
                            )}
                        </>
                    )}
                </div>
            )}
        </span>
    );
}
