from pathlib import Path


def test_rag_returns_relevant_sources_and_rejects_unrelated_queries():
    from app.rag.retriever import KnowledgeRetriever

    retriever = KnowledgeRetriever()
    thyroid = retriever.search("elevated TSH with normal Free T4", 5)
    unrelated = retriever.search("quantum entanglement cooking", 5)

    assert thyroid
    assert thyroid[0]["source"] == "laboratory_results_reference.txt"
    assert thyroid[0]["score"] >= 0.08
    assert unrelated == []


def test_xray_missing_checkpoint_is_explicit(monkeypatch, tmp_path):
    from app.ml import image_model

    model = image_model.XRayModel()
    model.model_path = tmp_path / "missing.pt"
    monkeypatch.setattr(image_model, "get_settings", lambda: type("Settings", (), {
        "xray_model_path": str(model.model_path),
        "xray_classes_path": str(tmp_path / "classes.json"),
        "project_root": Path(tmp_path),
    })())
    model = image_model.XRayModel()

    try:
        model.predict(str(tmp_path / "missing.png"))
    except FileNotFoundError as exc:
        assert "X-ray model not found" in str(exc)
    else:
        raise AssertionError("Missing checkpoint did not fail explicitly")
