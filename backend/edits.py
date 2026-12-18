"""Transactional application of validated photo and selection-wide edits."""
from fastapi import HTTPException

from .contracts import Grade, Instruction, InstructionResult, Photo, Recipe, Record
from .database import Store, snapshot
from .intelligence import claude

COLOR = {"style", "exposure", "contrast", "saturation", "warmth", "tint", "highlights",
         "shadows", "whites", "blacks", "shadow_warmth", "highlight_warmth"}


def check_version(record: Record, expected: Recipe | None):
    if expected is not None and record.recipe != expected:
        raise HTTPException(409, "Saved edits changed. Reload and compare your draft before saving.")


def apply_grade(store: Store, pid: str, grade: Grade) -> list[Record]:
    records = [r for r in store.records(pid) if r.selected]
    if not records or snapshot(records) != grade.selection_token:
        raise HTTPException(409, "Selection or saved edits changed. Request a new grade.")
    adjustments = grade.adjustments.model_dump(exclude_unset=True)
    if not adjustments or adjustments.keys() - COLOR:
        raise HTTPException(422, "A shared grade can only adjust color and tone.")
    for r in records:
        r.recipe = Recipe.model_validate(r.recipe.model_dump() | adjustments)
        r.manual = True
    with store.connection(True) as db:
        store.save(db, records)
    return records


def instruct(store: Store, pid: str, fid: str, body: Instruction) -> InstructionResult:
    if not body.allow_ai:
        raise HTTPException(403, "Explicit consent is required for this request.")
    record = store.record(pid, fid)
    check_version(record, body.expected)
    frame = store.frame(record)
    base = body.recipe or record.recipe
    if body.batch and (not record.selected or base != record.recipe):
        raise HTTPException(409, "Use a selected photo and save its draft before requesting a group grade.")
    try:
        proposal, explanation = claude.propose(
            frame, base, body.instruction, frame.original.parent / "cache", body.allow_ai,
            [t.model_dump() for t in body.history], body.batch)
    except claude.UnsupportedEdit as exc:
        raise HTTPException(422, str(exc)) from None
    except claude.AIUnavailable:
        raise HTTPException(503, "The AI provider could not complete this request. Check the server key, connection and request limit. Manual editing is available.") from None
    if proposal == base:
        raise HTTPException(422, "No supported changes were proposed. Try a more specific request.")
    apply = body.mode == "autonomous"
    grade = None
    count = 1
    if body.batch:
        records = [r for r in store.records(pid) if r.selected]
        count = len(records)
        changes = {k:v for k,v in proposal.model_dump().items() if v != base.model_dump()[k]}
        if changes.keys() - COLOR:
            raise HTTPException(422, "Group edits support only color and tone.")
        grade = {"selection_token": snapshot(records), "adjustments": changes}
        if apply:
            updated = apply_grade(store, pid, Grade.model_validate(grade))
            record = next(r for r in updated if r.id == fid)
    elif apply:
        record.recipe = proposal
        record.manual = True
        with store.connection(True) as db:
            store.save(db, [record])
    return InstructionResult(**record.model_dump(include=set(Photo.model_fields)), proposed_recipe=proposal,
                             applied=apply, explanation=explanation, grade=grade, affected=count)
