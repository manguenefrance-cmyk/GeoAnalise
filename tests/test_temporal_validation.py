"""Invalid temporal requests must not allocate jobs or spend attempts."""

from uuid import uuid4

import pytest
from sqlalchemy import func, select

from services.api.db import AOI, Analysis, Job, Scene, Session


@pytest.mark.parametrize(
    "variant,code",
    [
        ("duplicate", "TEMPORAL_ORDER_REQUIRED"),
        ("reversed", "TEMPORAL_ORDER_REQUIRED"),
        ("equal_instant", "TEMPORAL_ORDER_REQUIRED"),
        ("missing_date", "TEMPORAL_ORDER_REQUIRED"),
        ("invalid_date", "TEMPORAL_ORDER_REQUIRED"),
        ("naive_date", "TEMPORAL_ORDER_REQUIRED"),
        ("other_index", "TEMPORAL_SEMANTICS_MISMATCH"),
        ("transformation", "TEMPORAL_SEMANTICS_MISMATCH"),
        ("other_area", "TEMPORAL_AOI_MISMATCH"),
        ("pending", "TWO_SUCCESSFUL_INPUTS_REQUIRED"),
    ],
)
def test_invalid_temporal_inputs_do_not_create_jobs(client, headers, seeded, variant, code):
    with Session() as db:
        scene = db.get(Scene, seeded["scenes"][0]["id"])
        inputs = []
        for date in ("2025-01-15T10:00:00Z", "2025-02-15T10:00:00Z"):
            analysis = Analysis(
                organization_id=scene.organization_id,
                project_id=seeded["project"]["id"],
                aoi_id=seeded["aoi"]["id"],
                scene_id=scene.id,
                operation_kind="index",
                operation_id="NDVI",
                status="succeeded",
                provenance={"sensor": "sentinel-2", "acquired_at": date},
            )
            db.add(analysis)
            db.flush()
            inputs.append(analysis)
        later = inputs[1]
        if variant == "equal_instant":
            later.provenance = {"sensor": "sentinel-2", "acquired_at": "2025-01-15T12:00:00+02:00"}
        elif variant in ("missing_date", "invalid_date", "naive_date"):
            dates = {
                "missing_date": None,
                "invalid_date": "not-a-date",
                "naive_date": "2025-02-15T10:00:00",
            }
            later.provenance = {"sensor": "sentinel-2", "acquired_at": dates[variant]}
        elif variant == "other_index":
            later.operation_id = "NBR"
        elif variant == "transformation":
            later.operation_kind = "band_ratio"
        elif variant == "other_area":
            original = db.get(AOI, seeded["aoi"]["id"])
            another = AOI(
                project_id=original.project_id,
                name="Different area",
                geometry=original.geometry,
                area_km2=original.area_km2,
            )
            db.add(another)
            db.flush()
            later.aoi_id = another.id
        elif variant == "pending":
            later.status = "queued"
        ids = [a.id for a in inputs]
        if variant == "duplicate":
            ids[1] = ids[0]
        elif variant == "reversed":
            ids.reverse()
        db.commit()
    before = client.get("/v1/usage", headers=headers).json()
    response = client.post(
        "/v1/analyses",
        headers={**headers, "Idempotency-Key": str(uuid4())},
        json={
            "project_id": seeded["project"]["id"],
            "aoi_id": seeded["aoi"]["id"],
            "operation_kind": "temporal_diff",
            "operation_id": "TEMPORAL_DIFFERENCE",
            "input_analysis_ids": ids,
        },
    )
    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == code
    after = client.get("/v1/usage", headers=headers).json()
    assert (after["attempted"], after["reserved"], after["settled"]) == (
        before["attempted"], before["reserved"], before["settled"]
    )
    with Session() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 0


def test_temporal_order_compares_instants_not_iso_strings():
    from services.api.temporal import validate_temporal_inputs

    inputs = [
        Analysis(
            id=str(uuid4()), project_id="project", aoi_id="area", status="succeeded",
            operation_kind="index", operation_id="NDVI",
            provenance={"acquired_at": date, "sensor": "sentinel-2"},
        )
        for date in ("2025-01-15T10:00:00+02:00", "2025-01-15T09:00:00Z")
    ]
    validate_temporal_inputs(inputs, aoi_id="area", project_id="project")
