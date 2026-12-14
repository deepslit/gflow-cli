"""`character_create_from_prompts`: a character Flow's editor generated, recorded (#1587)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from gflow_cli.api.transports.migrated_character import CreatedCharacter
from gflow_cli.data.queries import list_images
from gflow_cli.data.recorder import OperationRecorder
from gflow_cli.data.repository import DataRepository
from gflow_cli.data.store import DataStore
from gflow_cli.errors import DataStoreError
from gflow_cli.services.character_create import character_create_from_prompts
from gflow_cli.services.image_usage import collect_image_usage

_CREATED = CreatedCharacter(entity_id="entity-1", workflow_ids=("wf-0",), media_ids=("m-0",))


async def _create(tmp_path: Path, recorder: OperationRecorder) -> object:
    client = MagicMock()
    client.create_character_from_prompts = AsyncMock(return_value=_CREATED)
    result = await character_create_from_prompts(
        client,
        recorder,
        profile_name="default",
        profile_dir=tmp_path / "profile_default",
        project_id="proj-1",
        name="Nora",
        face_prompt="a calm face",
        voice="Aoede",
    )
    kwargs = client.create_character_from_prompts.await_args.kwargs
    assert (kwargs["face_prompt"], kwargs["body_prompt"], kwargs["name"]) == (
        "a calm face",
        None,
        "Nora",
    )
    return result


async def test_the_operation_is_recorded_with_which_character_it_made(tmp_path: Path) -> None:
    db = tmp_path / "gflow.db"
    with DataStore.open(db) as store:
        result = await _create(
            tmp_path, OperationRecorder(DataRepository(store), prompt_mode="store")
        )
        (status, op_model, raw) = store.conn.execute(
            "SELECT status, model, metadata_json FROM operations WHERE mode = 'character'"
        ).fetchone()
    assert result.entity_id == "entity-1"  # type: ignore[attr-defined]
    meta = json.loads(raw)
    assert status == "succeeded"
    assert op_model == "NARWHAL"
    assert (meta["entity_id"], meta["workflow_ids"]) == ("entity-1", ["wf-0"])
    images = list_images(db_path=db, profile="default", limit=10, offset=0)
    assert [(img.media_id, img.model) for img in images] == [("m-0", "NARWHAL")]
    usage = collect_image_usage(profile="default", db_path=db)
    assert [(w["pool"], w["images"]) for w in usage["windows"]] == [
        ("Nano Banana 2.1 & 2 Lite", 1),
    ]


async def test_an_editor_generated_row_left_started_is_never_resumed(tmp_path: Path) -> None:
    """The labs saga resumes only its own rows: resuming this one would generate again
    into a character this run already finished."""
    with DataStore.open(tmp_path / "gflow.db") as store:
        repo = DataRepository(store)
        recorder = OperationRecorder(repo, prompt_mode="store")
        failure = DataStoreError(detail="database is locked")
        recorder.record_character_completed = MagicMock(side_effect=failure)  # type: ignore[method-assign]
        recorder.record_character_abandoned = MagicMock(side_effect=failure)  # type: ignore[method-assign]

        await _create(tmp_path, recorder)

        (status,) = store.conn.execute(
            "SELECT status FROM operations WHERE mode = 'character'"
        ).fetchone()
        assert status == "started"
        assert repo.find_incomplete_character("proj-1", "Nora") is None


async def test_a_labs_saga_row_left_started_is_still_resumed(tmp_path: Path) -> None:
    with DataStore.open(tmp_path / "gflow.db") as store:
        repo = DataRepository(store)
        OperationRecorder(repo, prompt_mode="store").record_character_started(
            profile_name="default",
            profile_dir=tmp_path / "profile_default",
            project_id="proj-1",
            entity_id="entity-9",
            name="Nora",
        )
        found = repo.find_incomplete_character("proj-1", "Nora")
    assert found is not None and found["entity_id"] == "entity-9"
