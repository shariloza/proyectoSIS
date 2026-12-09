import importlib.util
import json
from pathlib import Path

import pytest

from app.machine_learning.artifact import (
    ArtifactError,
    load_model,
    runtime_dependencies,
    serialize_model,
    sha256_of,
)
from app.machine_learning.dataset import PreparedDataset
from app.machine_learning.train import TrainedModel, train_model, write_metadata
from app.machine_learning.training import Candidate, train

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.fixture
def trained(prepared: PreparedDataset, fast_candidates: list[Candidate]) -> TrainedModel:
    return train_model(
        prepared.features,
        prepared.target,
        version_name="v-test",
        data_summary=prepared.report,
        active_roc_auc=None,
        candidates=fast_candidates,
    )


def test_metadata_contains_everything_required_by_section_6_2(trained: TrainedModel) -> None:
    required = {
        "version",
        "trained_at",
        "data",
        "algorithm",
        "hyperparameters",
        "metrics",
        "dependencies",
        "model_sha256",
        "status",
        "random_seed",
        "preprocessing_version",
    }
    assert required <= trained.metadata.keys()
    assert len(trained.metadata["model_sha256"]) == 64
    assert trained.metadata["data"]["training_rows"] > 0
    assert set(trained.metadata["data"]["split_sizes"]) == {"train", "validation", "test"}


def test_roundtrip_gives_identical_predictions(
    prepared: PreparedDataset, fast_candidates: list[Candidate]
) -> None:
    original = train(prepared.features, prepared.target, fast_candidates).model
    content = serialize_model(original)

    reloaded = load_model(content, sha256_of(content), runtime_dependencies())

    rows = prepared.features.head(20)
    assert (original.predict_proba(rows) == reloaded.predict_proba(rows)).all()


def test_regression_check_is_added_when_there_is_an_active_model(
    prepared: PreparedDataset, fast_candidates: list[Candidate]
) -> None:
    trained = train_model(
        prepared.features,
        prepared.target,
        version_name="v-retrain",
        data_summary=prepared.report,
        active_roc_auc=0.99,
        candidates=fast_candidates,
    )

    assert trained.metadata["acceptance"]["criteria"][-1]["code"] == "C9"


def test_tampered_model_is_rejected(trained: TrainedModel) -> None:
    with pytest.raises(ArtifactError, match="alterado"):
        load_model(
            trained.serialized_model + b"tampered",
            trained.metadata["model_sha256"],
            trained.metadata["dependencies"],
        )


def test_incompatible_library_version_is_rejected(trained: TrainedModel) -> None:
    dependencies = trained.metadata["dependencies"] | {"scikit-learn": "0.24.0"}

    with pytest.raises(ArtifactError, match=r"incompatible.*scikit-learn"):
        load_model(trained.serialized_model, trained.metadata["model_sha256"], dependencies)


def test_exported_metadata_feeds_the_chart_script(trained: TrainedModel, tmp_path: Path) -> None:
    path = tmp_path / "metadata.json"
    write_metadata(trained.metadata, path)

    exported = json.loads(path.read_text(encoding="utf-8"))
    assert exported["version"] == "v-test"
    assert "roc_curve" in exported["metrics"]["test"]

    spec = importlib.util.spec_from_file_location("figures", SCRIPTS / "figures.py")
    assert spec is not None and spec.loader is not None
    figures = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(figures)
    for chart in (figures.model_comparison, figures.confusion, figures.roc, figures.class_metrics):
        chart(exported, tmp_path)
    assert len(list(tmp_path.glob("*.png"))) == 4
