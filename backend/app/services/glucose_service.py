import uuid
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.glucose_record import GlucoseRecord
from app.schemas.glucose_record import GlucoseRecordCreate, GlucoseRecordUpdate


def get_glucose_record_by_id(
    db: Session, record_id: uuid.UUID
) -> Optional[GlucoseRecord]:
    """Retrieve a single glucose record by id."""
    stmt = select(GlucoseRecord).where(GlucoseRecord.id == record_id)
    return db.scalars(stmt).first()


def list_glucose_records(
    db: Session,
    user_id: uuid.UUID,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    context: Optional[str] = None,
    unit: Optional[str] = None,
    skip: int = 0,
    limit: int = 50,
) -> List[GlucoseRecord]:
    """Retrieve glucose records for a user with optional filtering and pagination."""
    stmt = select(GlucoseRecord).where(GlucoseRecord.user_id == user_id)

    if start_time:
        stmt = stmt.where(GlucoseRecord.measured_at >= start_time)
    if end_time:
        stmt = stmt.where(GlucoseRecord.measured_at <= end_time)
    if context:
        stmt = stmt.where(GlucoseRecord.measurement_context == context)
    if unit:
        stmt = stmt.where(GlucoseRecord.unit == unit)

    stmt = stmt.order_by(GlucoseRecord.measured_at.desc()).offset(skip).limit(limit)
    return list(db.scalars(stmt).all())


def create_glucose_record(
    db: Session, record_in: GlucoseRecordCreate
) -> GlucoseRecord:
    """Create a new blood glucose record."""
    measured_time = record_in.measured_at or datetime.now(timezone.utc)
    record = GlucoseRecord(
        user_id=record_in.user_id,
        measured_at=measured_time,
        glucose_value=record_in.glucose_value,
        unit=record_in.unit,
        measurement_context=record_in.measurement_context,
        note=record_in.note,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def update_glucose_record(
    db: Session, record_id: uuid.UUID, record_in: GlucoseRecordUpdate
) -> Optional[GlucoseRecord]:
    """Update an existing glucose record."""
    record = get_glucose_record_by_id(db, record_id)
    if not record:
        return None

    update_data = record_in.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(record, field, value)

    db.commit()
    db.refresh(record)
    return record


def delete_glucose_record(db: Session, record_id: uuid.UUID) -> bool:
    """Delete a glucose record by id."""
    record = get_glucose_record_by_id(db, record_id)
    if not record:
        return False
    db.delete(record)
    db.commit()
    return True


MGDL_PER_MMOL = 18.0182


def _to_mmol(value: float, unit: str) -> float:
    return value if unit == "mmol/L" else value / MGDL_PER_MMOL


def _from_mmol(mmol: float, target_unit: str) -> float:
    return mmol if target_unit == "mmol/L" else mmol * MGDL_PER_MMOL


def get_glucose_statistics(
    db: Session, user_id: uuid.UUID, unit: str = "mmol/L"
) -> dict:
    """
    Calculate clinical summary statistics (count, avg, min, max, fasting/post-meal avg,
    Time-in-Range 3.9–10.0 mmol/L, GMI estimated HbA1c) across ALL user readings,
    automatically converting mixed mmol/L and mg/dL readings into the requested unit.
    """
    stmt = select(GlucoseRecord).where(GlucoseRecord.user_id == user_id)
    records = list(db.scalars(stmt).all())

    if not records:
        return {
            "user_id": user_id,
            "count": 0,
            "avg_value": None,
            "min_value": None,
            "max_value": None,
            "unit": unit,
            "fasting_avg": None,
            "post_meal_avg": None,
            "time_in_range_pct": None,
            "estimated_hba1c": None,
            "hypo_count": 0,
            "hyper_count": 0,
        }

    mmol_values: List[float] = []
    converted_values: List[float] = []
    fasting_vals: List[float] = []
    post_meal_vals: List[float] = []
    in_range_count = 0
    hypo_count = 0
    hyper_count = 0

    for rec in records:
        mmol = _to_mmol(float(rec.glucose_value), rec.unit)
        conv = _from_mmol(mmol, unit)
        mmol_values.append(mmol)
        converted_values.append(conv)

        if rec.measurement_context in ("fasting", "before_meal"):
            fasting_vals.append(conv)
        elif rec.measurement_context == "after_meal":
            post_meal_vals.append(conv)

        if mmol < 3.9:
            hypo_count += 1
        elif mmol >= 13.9:
            hyper_count += 1

        if 3.9 <= mmol <= 10.0:
            in_range_count += 1

    decimals = 1 if unit == "mg/dL" else 2
    mean_mmol = sum(mmol_values) / len(mmol_values)
    mean_mgdl = mean_mmol * MGDL_PER_MMOL
    # GMI (Glucose Management Indicator, Bergenstal et al. Diabetes Care 2018) when >= 3 readings
    est_hba1c = (
        round(3.31 + 0.02392 * mean_mgdl, 1) if len(mmol_values) >= 3 else None
    )

    return {
        "user_id": user_id,
        "count": len(converted_values),
        "avg_value": round(sum(converted_values) / len(converted_values), decimals),
        "min_value": round(min(converted_values), decimals),
        "max_value": round(max(converted_values), decimals),
        "unit": unit,
        "fasting_avg": (
            round(sum(fasting_vals) / len(fasting_vals), decimals)
            if fasting_vals
            else None
        ),
        "post_meal_avg": (
            round(sum(post_meal_vals) / len(post_meal_vals), decimals)
            if post_meal_vals
            else None
        ),
        "time_in_range_pct": round((in_range_count / len(mmol_values)) * 100.0, 1),
        "estimated_hba1c": est_hba1c,
        "hypo_count": hypo_count,
        "hyper_count": hyper_count,
    }

