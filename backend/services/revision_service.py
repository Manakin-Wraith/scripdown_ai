"""
Revision Service - Script Version Comparison and Import

This module handles:
1. Importing new script revisions (PDF or FDX upload)
2. Comparing scenes between versions (diff)
3. Tracking changes and creating version history
"""

import re
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass
from enum import Enum
from datetime import datetime

from services.fdx_parser import parse_fdx_upload
from services.scene_records import build_scene_record
from services.screenplay_parser import parse_screenplay


class ChangeType(Enum):
    UNCHANGED = "unchanged"
    MODIFIED = "modified"
    ADDED = "added"
    REMOVED = "removed"


@dataclass
class SceneDiff:
    """Represents a difference between two scene versions."""
    change_type: ChangeType
    scene_number: str
    old_scene: Optional[Dict] = None
    new_scene: Optional[Dict] = None
    similarity_score: float = 0.0
    changes: List[str] = None
    
    def __post_init__(self):
        if self.changes is None:
            self.changes = []
    
    def to_dict(self):
        return {
            'change_type': self.change_type.value,
            'scene_number': self.scene_number,
            'old_scene': self.old_scene,
            'new_scene': self.new_scene,
            'similarity_score': self.similarity_score,
            'changes': self.changes
        }


def calculate_text_similarity(text1: str, text2: str) -> float:
    """
    Calculate similarity between two text strings using Jaccard similarity.
    Returns a value between 0 (completely different) and 1 (identical).
    """
    if not text1 or not text2:
        return 0.0
    
    # Normalize texts
    words1 = set(text1.lower().split())
    words2 = set(text2.lower().split())
    
    if not words1 and not words2:
        return 1.0
    if not words1 or not words2:
        return 0.0
    
    intersection = words1.intersection(words2)
    union = words1.union(words2)
    
    return len(intersection) / len(union) if union else 0.0


def _normalize(text: str) -> str:
    return ' '.join((text or '').split())


def _heading(scene: Dict) -> str:
    """The heading line as written in the script. Not the `setting` column:
    AI analysis rewrites that after upload."""
    lines = (scene.get('scene_text') or '').strip().splitlines()
    return _normalize(lines[0]).upper() if lines else ''


def _match_score(old: Dict, new: Dict) -> float:
    """How likely two scenes are the same scene. 0 means no match."""
    old_text, new_text = _normalize(old.get('scene_text')), _normalize(new.get('scene_text'))
    same_number = old.get('scene_number') == new.get('scene_number')
    if old_text and old_text == new_text:
        return 3.0 + same_number  # number only breaks ties between identical scenes
    similarity = calculate_text_similarity(old_text, new_text)
    same_heading = bool(_heading(old)) and _heading(old) == _heading(new)
    if similarity >= 0.5 or (same_heading and (similarity >= 0.2 or same_number)):
        return similarity + 0.5 * same_heading + 0.1 * same_number
    return 0.0


def match_scenes(old_scenes: List[Dict], new_scenes: List[Dict]) -> Dict[int, int]:
    """
    One-to-one matching by content, best pairs first. Returns
    {new_index: old_index}. Scene numbers can't be the key: scripts without
    printed numbers are numbered by position, so one inserted scene shifts
    every number after it.
    """
    pairs = []
    for n, new in enumerate(new_scenes):
        for o, old in enumerate(old_scenes):
            score = _match_score(old, new)
            if score > 0:
                pairs.append((-score, abs(n - o), n, o))

    matches, used_old = {}, set()
    for _, _, n, o in sorted(pairs):
        if n not in matches and o not in used_old:
            matches[n] = o
            used_old.add(o)
    return matches


def compare_scene_content(old_scene: Dict, new_scene: Dict) -> Tuple[bool, List[str]]:
    """
    Compare two matched scenes and return whether they differ and what changed.
    """
    changes = []
    if old_scene.get('is_omitted'):
        changes.append("Scene restored")

    if _normalize(old_scene.get('scene_text')) != _normalize(new_scene.get('scene_text')):
        if _heading(old_scene) != _heading(new_scene):
            changes.append(f"Heading changed: {_heading(old_scene)} → {_heading(new_scene)}")
        changes.append("Scene content modified")

    return len(changes) > 0, changes


def diff_script_versions(old_scenes: List[Dict], new_scenes: List[Dict]) -> List[SceneDiff]:
    """
    Compare two versions of a script and return a list of differences.
    
    Args:
        old_scenes: `scenes` rows for the script
        new_scenes: scene records from extract_scenes_from_pdf/_fdx
    
    Returns:
        List of SceneDiff objects describing all changes
    """
    diffs = []
    matches = match_scenes(old_scenes, new_scenes)

    for n, new_scene in enumerate(new_scenes):
        old_scene = old_scenes[matches[n]] if n in matches else None

        if old_scene is None:
            diffs.append(SceneDiff(
                change_type=ChangeType.ADDED,
                scene_number=new_scene.get('scene_number', '?'),
                new_scene=new_scene,
                changes=['New scene added']
            ))
            continue

        has_changes, changes = compare_scene_content(old_scene, new_scene)
        diffs.append(SceneDiff(
            change_type=ChangeType.MODIFIED if has_changes else ChangeType.UNCHANGED,
            scene_number=new_scene.get('scene_number', '?'),
            old_scene=old_scene,
            new_scene=new_scene,
            similarity_score=calculate_text_similarity(
                old_scene.get('scene_text'), new_scene.get('scene_text')),
            changes=changes
        ))

    # Removed: in old but not matched. Already-omitted scenes stay as they are.
    matched_old = set(matches.values())
    for o, old_scene in enumerate(old_scenes):
        if o not in matched_old and not old_scene.get('is_omitted'):
            diffs.append(SceneDiff(
                change_type=ChangeType.REMOVED,
                scene_number=old_scene.get('scene_number', '?'),
                old_scene=old_scene,
                changes=['Scene removed']
            ))

    def scene_sort_key(diff):
        num = str(diff.scene_number)
        match = re.match(r'(\d+)([A-Z]*)', num)
        return (int(match.group(1)), match.group(2)) if match else (0, num)

    diffs.sort(key=scene_sort_key)

    return diffs


def _records(parsed_scenes, full_text: str = '') -> List[Dict]:
    # Zero scenes would mark every existing scene as omitted.
    if not parsed_scenes:
        raise ValueError('No scenes could be detected in this file, so nothing was changed.')
    records = []
    for ps in parsed_scenes:
        record = build_scene_record(ps, full_text)
        # Offsets point into the new file's text; scripts.full_text is still the old one.
        record['text_start'] = record['text_end'] = None
        records.append(record)
    return records


def extract_scenes_from_pdf(file_path: str) -> List[Dict]:
    """
    Extract scenes from a revised PDF with the same parser the upload uses, so
    an unedited scene produces identical text.
    """
    parsed_scenes, _meta = parse_screenplay(file_path, locale_codes=["en", "af"])
    return _records(parsed_scenes)


def extract_scenes_from_fdx(file_path: str) -> List[Dict]:
    """Same record shape as extract_scenes_from_pdf, from a Final Draft file."""
    _pages_data, full_text, _metadata, parsed_scenes = parse_fdx_upload(file_path)
    return _records(parsed_scenes, full_text)


def next_version_number(supabase, script_id: str) -> int:
    """The version_number the next script_versions row for this script gets."""
    result = supabase.table('script_versions').select('version_number').eq(
        'script_id', script_id
    ).order('version_number', desc=True).limit(1).execute()
    if result.data:
        return result.data[0]['version_number'] + 1
    return 1


def is_script_owned_path(script_id: str, path: Optional[str]) -> bool:
    """True only for a storage path inside this script's own folder."""
    if not path or not script_id:
        return False
    if path.startswith('/') or '..' in path:
        return False
    return path.startswith(f"{script_id}/")


def create_version_record(supabase, script_id: str, revision_color: str,
                          pdf_path: str = None, notes: str = None,
                          version_number: Optional[int] = None) -> Dict:
    """
    Create a new script version record in the database.

    version_number: pass the number already used to name the stored PDF so
    path and row agree; None computes the next one.
    """
    next_version = (version_number if version_number is not None
                    else next_version_number(supabase, script_id))

    # Create version record
    version_data = {
        'script_id': script_id,
        'version_number': next_version,
        'revision_color': revision_color,
        'pdf_path': pdf_path,
        'notes': notes,
        'imported_at': datetime.utcnow().isoformat()
    }
    
    result = supabase.table('script_versions').insert(version_data).execute()
    
    return result.data[0] if result.data else None


def apply_revision_changes(supabase, script_id: str, version_id: str, 
                           diffs: List[SceneDiff], new_scenes: List[Dict]) -> Dict:
    """
    Apply the changes from a revision import to the database.
    
    This will:
    1. Update existing scenes that were modified
    2. Add new scenes
    3. Mark removed scenes as omitted
    4. Create scene_history records for all changes

    Added and modified scenes are reset to analysis_status='pending' —
    their old AI-derived breakdown data no longer matches the new scene
    text/header. stats['reanalysis_scene_ids'] lists their ids so the
    caller can re-queue AI analysis for exactly those scenes.
    """
    stats = {
        'added': 0,
        'modified': 0,
        'removed': 0,
        'unchanged': 0,
        'reanalysis_scene_ids': []
    }

    def record_history(scene_id, change_type, previous_data):
        supabase.table('scene_history').insert({
            'scene_id': scene_id,
            'version_id': version_id,
            'change_type': change_type,
            'previous_data': previous_data
        }).execute()

    def position_fields(old, new):
        # A locked (shooting script) scene keeps its number.
        fields = {k: new.get(k) for k in ('scene_order', 'page_start', 'page_end')}
        if not old.get('locked_scene_number'):
            fields['scene_number'] = new.get('scene_number')
        return fields

    for diff in diffs:
        old, new = diff.old_scene, diff.new_scene

        if diff.change_type == ChangeType.ADDED:
            result = supabase.table('scenes').insert(
                {**new, 'script_id': script_id, 'revision_number': 1}
            ).execute()
            if result.data:
                new_scene_id = result.data[0]['id']
                record_history(new_scene_id, 'created', None)
                stats['reanalysis_scene_ids'].append(new_scene_id)
            stats['added'] += 1

        elif diff.change_type == ChangeType.MODIFIED:
            previous_data = {k: old.get(k) for k in
                             ('scene_number', 'int_ext', 'setting', 'time_of_day', 'scene_text')}
            # analysis_status reset to 'pending' (from the record): the old AI
            # breakdown was derived from text that no longer matches.
            update_data = {k: v for k, v in new.items() if k not in ('scene_number', 'is_manual')}
            update_data.update(position_fields(old, new))
            update_data.update({
                'revision_number': (old.get('revision_number') or 0) + 1,
                'is_omitted': False,
                'omitted_at': None,
            })
            supabase.table('scenes').update(update_data).eq('id', old['id']).execute()
            record_history(old['id'], 'modified', previous_data)
            stats['reanalysis_scene_ids'].append(old['id'])
            stats['modified'] += 1

        elif diff.change_type == ChangeType.REMOVED:
            supabase.table('scenes').update({
                'is_omitted': True,
                'omitted_at': datetime.utcnow().isoformat()
            }).eq('id', old['id']).execute()
            record_history(old['id'], 'omitted', {'is_omitted': False})
            stats['removed'] += 1

        else:  # UNCHANGED — keep the breakdown, follow the new order and pages
            if old and new:
                supabase.table('scenes').update(
                    position_fields(old, new)).eq('id', old['id']).execute()
            stats['unchanged'] += 1

    return stats


def get_version_history(supabase, script_id: str) -> List[Dict]:
    """
    Get the version history for a script.
    """
    result = supabase.table('script_versions').select('*').eq(
        'script_id', script_id
    ).order('version_number', desc=True).execute()
    
    return result.data if result.data else []


def get_version_diff(supabase, script_id: str, version_id: str, 
                     compare_to_version_id: str = None) -> List[Dict]:
    """
    Get the diff for a specific version compared to another version.
    If compare_to_version_id is not provided, compares to the previous version.
    """
    # Get the version
    version_result = supabase.table('script_versions').select('*').eq(
        'id', version_id
    ).single().execute()
    
    if not version_result.data:
        return []
    
    version = version_result.data
    
    # Get comparison version
    if compare_to_version_id:
        compare_result = supabase.table('script_versions').select('*').eq(
            'id', compare_to_version_id
        ).single().execute()
        compare_version = compare_result.data
    else:
        # Get previous version
        compare_result = supabase.table('script_versions').select('*').eq(
            'script_id', script_id
        ).lt('version_number', version['version_number']).order(
            'version_number', desc=True
        ).limit(1).execute()
        compare_version = compare_result.data[0] if compare_result.data else None
    
    if not compare_version:
        return []
    
    # Get scene history for this version
    history_result = supabase.table('scene_history').select(
        '*, scenes!scene_history_scene_id_fkey(*)'
    ).eq('version_id', version_id).execute()
    
    return history_result.data if history_result.data else []
